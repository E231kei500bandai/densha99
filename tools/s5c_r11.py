"""Stage 5c round 11 (R117 - R119): pictures of the twin's G face (offline
look code; floats are fine here). python3 tools/s5c_r11.py [depth|frames|all]"""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s5c_look as L                                    # noqa: E402
import s5c_r10 as R                                     # noqa: E402
from densha import consts as C                          # noqa: E402
from densha.gpu import hud2, hudart2 as A               # noqa: E402

OUT = os.path.join(L.PROJECT, "docs", "s5c")


def save(img, name):
    path = os.path.join(OUT, "look_r11_{}.png".format(name))
    Image.fromarray(img).save(path, optimize=True)
    print(path)
    return path


def _twin_text(img, face, text, x, y, fill, f=None):
    """Draw text in the twin's face (f: a VFace to use in place of the built one)."""
    keep = A.VF[face], hud2.VROMS[face]
    if f is not None:
        A.VF[face], hud2.VROMS[face] = f, np.asarray(f.rom, dtype=np.int64)
    try:
        it = hud2.item(face, x, y, text, style=fill)
        run = hud2.vlay_out([it], lambda n: 0, 1)[0]
        for yy in range(max(y - 12, 0), min(y + 90, img.shape[0])):
            if face == "Z":
                img[yy] = hud2.stamp_row(yy, run, img[yy])
            else:
                img[yy] = hud2.vtext_row(yy, [run], img[yy])
    finally:
        A.VF[face], hud2.VROMS[face] = keep
    return img


SPEC = {"H": R.HERO_G, "W": R.WORK_G, "T": R.LABEL_T, "Z": R.STAMP_T}


def depth_sheet():
    """BRAKE ZONE!, PERFECT STOP! and the hero and working numbers: the look
    render (full anti-aliasing) beside the ROMs (2-bit with the blend on the
    ink edge, 2-bit with it on the outer edge; the stamp's 1-bit ink with the
    derived outline), over sky and over black / the red bar, at 1:1 and 3x."""
    sky = R.sky_above(0)
    sky_bg = np.concatenate([sky, sky[::-1]], axis=0)[:110]             # 110 rows of the strip's sky
    outer = {n: A.build_vface(n, edge="outer") for n in ("H", "W")}
    samples = [("Z", "BRAKE ZONE!", A.Z_FILL["gold"], tuple(A.STAMP_FILL["gold"]), 560),
               ("Z", "PERFECT STOP!", A.Z_FILL["gold"], tuple(A.STAMP_FILL["gold"]), 640),
               ("H", "1900", "g_dist", "g_dist", 190),
               ("W", "1:32.4 001250", 0xFFF, 0xFFF, 260)]
    blocks = []
    for face, text, _, lookfill, w in samples:
        bgs = (("sky", sky_bg), ("red bar", np.full((110, 800), 0xE11, dtype=np.int64))) if face == "Z" else \
            (("sky", sky_bg), ("black", np.zeros((110, 800), dtype=np.int64)))
        for bname, bg in bgs:
            cells = []
            look = bg[:, :w].copy()
            fill_l = lookfill if not isinstance(lookfill, str) else {"g_dist": "g_dist"}[lookfill]
            R.RAMP.setdefault("g_dist", A.V_RAMPS["g_dist"])
            R.vtext(look, text, 8, 20, SPEC[face], fill_l)
            cells.append(("look render (full AA)", look))
            fill_t = lookfill if isinstance(lookfill, (int, str)) else lookfill
            if face == "Z":
                cells.append(("ROM: 1-bit ink, derived outline", _twin_text(bg.copy(), "Z", text, 8, 20, fill_t)[:, :w]))
            else:
                cells.append(("ROM 2-bit, blend on the ink edge", _twin_text(bg.copy(), face, text, 8, 20, fill_t)[:, :w]))
                cells.append(("ROM 2-bit, blend on the outer edge",
                              _twin_text(bg.copy(), face, text, 8, 20, fill_t, outer[face])[:, :w]))
            row1 = []
            for cap, im in cells:
                row1 += [L._cap(L.rgb8(im), "{} {} on {}".format(text, cap, bname)), np.zeros((130, 8, 3), np.uint8)]
            one = np.concatenate(row1[:-1], axis=1)
            three = np.concatenate([np.concatenate([L.rgb8(im).repeat(3, 0).repeat(3, 1),
                                                    np.zeros((330, 12, 3), np.uint8)], axis=1)
                                    for _, im in cells], axis=1)
            blocks += [one, three]
    width = max(b.shape[1] for b in blocks)
    pad = [np.concatenate([b, np.zeros((b.shape[0], width - b.shape[1], 3), np.uint8)], axis=1) for b in blocks]
    out = []
    for b in pad:
        out += [b, np.full((10, width, 3), 40, np.uint8)]
    return save(np.concatenate(out, axis=0), "depth")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("depth", "all"):
        depth_sheet()
