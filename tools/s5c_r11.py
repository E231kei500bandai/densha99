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


def frames(names=None):
    """Every moment through the twin (hud2.compose): look_r11_<view>.png."""
    views, sts = L.game()
    out = {}
    for name, cap, v, st in L.moments(views, sts):
        if names and name not in names:
            continue
        img = L.rgb8(L.frame(v, st))
        out[name] = img
        save(img, name)
    return out


SIX = ("cruising", "accelerating", "brake_zone", "emergency", "ats", "perfect_stop")


def _png(name):
    return np.asarray(Image.open(os.path.join(OUT, name)).convert("RGB"))


def _hcat(ims, gap=8):
    out = []
    for im in ims:
        out += [im, np.zeros((im.shape[0], gap, 3), np.uint8)]
    return np.concatenate(out[:-1], axis=1)


def _vcat(ims, gap=8):
    w = max(im.shape[1] for im in ims)
    out = []
    for im in ims:
        im = np.concatenate([im, np.zeros((im.shape[0], w - im.shape[1], 3), np.uint8)], axis=1)
        out += [im, np.zeros((gap, w, 3), np.uint8)]
    return np.concatenate(out[:-1], axis=0)


def vs_g():
    """The twin (round 11) beside the look render of G, six views, 1:1."""
    rows = [_hcat([L._cap(_png("look_r10G_{}.png".format(n)), n + ": G (look render)"),
                   L._cap(_png("look_r11_{}.png".format(n)), n + ": round 11 (twin)")]) for n in SIX]
    return save(_vcat(rows), "vs_G")


def lamps_3x():
    """The lamp row and the EB plate at 3x, unlit and lit: G's look render
    (cruising, and its ats and emergency views) beside the twin (unlit, and
    every lamp and the plate forced lit)."""
    from densha.fixtures import CRUISING
    lit = CRUISING.replace(power_cut=1, gap_mask=0xFFFF, ats=1, overspeed=1, eb_armed=1, eb_dump=1, frame_ctr=0x04)
    crop = lambda im: im[518:600, 0:620].repeat(3, 0).repeat(3, 1)
    strips = [L._cap(crop(_png("look_r10G_cruising.png")), "G unlit (look render)"),
              L._cap(crop(L.rgb8(L.frame(CRUISING.replace(frame_ctr=0x04)))), "round 11 unlit (twin)"),
              L._cap(crop(_png("look_r10G_ats.png")), "G ats (look render)"),
              L._cap(crop(_png("look_r10G_emergency.png")), "G emergency (look render)"),
              L._cap(crop(L.rgb8(L.frame(lit))), "round 11, every lamp and the EB plate lit (twin)")]
    return save(_vcat(strips, 12), "lamps_3x")


def type_sheets():
    """Every face's set at 1:1 on black and on the strip's sky, and at 3x."""
    sky = hud2.sky_strip_row
    rows = []
    texts = [("H", "0123456789", "g_dist"), ("W", "0123456789 :.+ PB", 0xFFF),
             ("T", "ABCDEFGHIJKLMNOPQRSTUVWXYZ 0123456789 .:-!/,+", A.STYLE_FLAT["grey"]),
             ("Z", "ABCDEFGHIKLMNOPRSTUVWYZ!. 9", tuple(A.STAMP_FILL["gold"])),
             ("Q", "0 120", 0xFFF), ("P", "ABCDEFGHIKLMNOPRSTUVWY- 0123456789", A.LAMP_AMBER[5])]
    for face, text, fill in texts:
        h = A.VF[face].rows + 16
        for bg in ("black", "sky"):
            img = np.zeros((h, 800), dtype=np.int64)
            if bg == "sky":
                for y in range(h):
                    img[y] = sky(min(y + 10, 79), 0)
            _twin_text(img, face, text, 8, 8 + A.VF[face].top, fill)
            rows.append(img)
    one = _vcat([L.rgb8(r) for r in rows], 4)
    save(one, "type_1x")
    w = 400
    three = _vcat([L.rgb8(r[:, :w]).repeat(3, 0).repeat(3, 1) for r in rows], 6)
    return save(three, "type_3x")


def approach():
    """BRAKE ZONE! over the approach at six distances, 96 frames into the
    banner: on while bt < POP_FRAMES and 60 m or more out (R126)."""
    from densha.fixtures import STATION_STOP
    from densha.view import Banner
    stop = [pf.stop_line for pf in C.ROUTE if pf.stopping and pf.stop_line > 0][0]
    cells = []
    for e in (-150000, -100000, -60000, -20000, -5000, -500):
        m = -e // 1000
        v = STATION_STOP.replace(pos_mm=stop + e, banner=Banner.BN_BRAKE_ZONE,
                                 dist_bcd=int(str(m), 16), frame_ctr=0x04)
        st = hud2.settle(v)
        on = "on" if hud2.pop_on(v, st) else "off"
        cells.append(L._cap(L.rgb8(L.frame(v, st)), "{} m to the stop, bt {}: BRAKE ZONE! {}".format(m, st.bt, on)))
    return save(_vcat([_hcat(cells[:3]), _hcat(cells[3:])]), "approach")


STRIP_VIEWS = ("cruising", "brake_zone", "stop_aspect")


def strip_frames():
    """The three strip views' frames (rows 0 .. 99) as uint8 RGB: cruising,
    brake_zone (CAUTION) and cruising with the STOP aspect."""
    from densha.view import Aspect
    views, sts = L.game()
    m = {n: (v, st) for n, cap, v, st in L.moments(views, sts)}
    v, st = m["cruising"]
    m["stop_aspect"] = (v.replace(aspect=Aspect(2)), st)
    return [L.rgb8(L.frame(*m[n]))[:100] for n in STRIP_VIEWS]


def strip_sheet(before="1d500577"):
    """docs/s5c/look_r11c_strip.png: the top 100 rows of each strip view,
    the tree at `before` above this tree's, at 1:1 and at 2x. The old tree
    is exported with git archive to a temporary folder and run there."""
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        arc = subprocess.run(["git", "-C", L.PROJECT, "archive", before, "tools"], check=True,
                             stdout=subprocess.PIPE).stdout
        subprocess.run(["tar", "-x", "-C", tmp], input=arc, check=True)
        out = os.path.join(tmp, "old.npy")
        # the old tree's own twin renders its frames (same views as strip_frames)
        code = ("import sys, numpy as np; sys.path[:0] = [{t!r}]; import s5c_look as L; "
                "from densha.view import Aspect; "
                "vs, sts = L.game(); m = {{n: (v, st) for n, c, v, st in L.moments(vs, sts)}}; "
                "v, st = m['cruising']; m['stop_aspect'] = (v.replace(aspect=Aspect(2)), st); "
                "np.save({o!r}, np.stack([L.rgb8(L.frame(*m[n]))[:100] for n in {names!r}]))"
                ).format(t=os.path.join(tmp, "tools"), o=out, names=STRIP_VIEWS)
        subprocess.run([sys.executable, "-c", code], check=True, cwd=os.path.join(tmp, "tools"))
        old = list(np.load(out))
    new = strip_frames()
    cells = []
    for n, a, b in zip(STRIP_VIEWS, old, new):
        cells.append(L._cap(a, "{}: before ({})".format(n, before)))
        cells.append(L._cap(b, "{}: round 11c".format(n)))
    one = _vcat(cells, 6)
    two = _vcat([c.repeat(2, 0).repeat(2, 1) for c in cells], 6)
    path = os.path.join(OUT, "look_r11c_strip.png")
    Image.fromarray(_vcat([one, two], 16)).save(path, optimize=True)
    print(path)
    return path


# ---- round 11d (R126): the stamps' new place, the alarm bar, NEXT_MODE
# The views' builder runs in this tree and in an exported older one (git
# archive), so it uses only what both have: s5c_look, hud2.settle, fixtures.
STAMP_VIEWS_SRC = """
def views(L, hud2):
    from densha import consts as C
    from densha.fixtures import STATION_STOP, PERFECT_STOP, CRUISING
    from densha.view import Banner, Mode
    vs, sts = L.game()
    m = {n: (v, st) for n, c, v, st in L.moments(vs, sts)}
    stop = [pf.stop_line for pf in C.ROUTE if pf.stopping and pf.stop_line > 0][0]
    out = []
    for e, n, lab in ((-150000, 10, "zone entry, 150 m, 0.2 s in"), (-100000, 60, "mid-approach, 100 m, 1 s in"),
                      (-59000, 10, "59 m, past the cut-off")):
        v = STATION_STOP.replace(pos_mm=stop + e, banner=Banner.BN_BRAKE_ZONE,
                                 dist_bcd=int(str(-e // 1000), 16), frame_ctr=0x04)
        out.append(("brake zone: " + lab, v, hud2.settle(v, n)))
    for n in ("perfect_stop", "result", "ready_go", "time_over", "emergency", "ats"):
        out.append((n, m[n][0], m[n][1]))
    return out
"""


def _views_here():
    ns = {}
    exec(STAMP_VIEWS_SRC, ns)
    return ns["views"](L, hud2)


def _old_frames(rev, src, call):
    """Frames from the tree at `rev` (git archive into a temporary folder):
    `src` defines the builder, `call` the expression that yields (label,
    view, st) triples there."""
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        arc = subprocess.run(["git", "-C", L.PROJECT, "archive", rev, "tools"], check=True,
                             stdout=subprocess.PIPE).stdout
        subprocess.run(["tar", "-x", "-C", tmp], input=arc, check=True)
        out = os.path.join(tmp, "old.npy")
        code = ("import sys, numpy as np; sys.path[:0] = [{t!r}]; import s5c_look as L; "
                "from densha.gpu import hud2\n{src}\n"
                "np.save({o!r}, np.stack([L.rgb8(L.frame(v, st)) for _, v, st in {call}]))"
                ).format(t=os.path.join(tmp, "tools"), o=out, src=src, call=call)
        subprocess.run([sys.executable, "-c", code], check=True, cwd=os.path.join(tmp, "tools"))
        return list(np.load(out))


def stamps_sheet(before="0729562b"):
    """docs/s5c/look_r11d_stamps.png at 1:1, three columns per view: 11c
    (the tree at `before`: under the strip), the midpoint (the default,
    STAMP_CY 161, the alarm bar round the stamps' place), and 215 (R126,
    its alarm bar centred on 168)."""
    vw = _views_here()
    old = _old_frames(before, STAMP_VIEWS_SRC, "views(L, hud2)")
    rows = []
    for (lab, v, st), o in zip(vw, old):
        mid = L.rgb8(L.frame(v, st))
        keep = (hud2.STAMP_CY, hud2.ALARM_CY)
        hud2.STAMP_CY, hud2.ALARM_CY = 215, 168
        try:
            hi = L.rgb8(L.frame(v, st))
        finally:
            hud2.STAMP_CY, hud2.ALARM_CY = keep
        rows.append(_hcat([L._cap(o, lab + ": 11c ({}), under the strip".format(before)),
                           L._cap(mid, lab + ": midpoint, cap centre {} (built)".format(hud2.STAMP_CY)),
                           L._cap(hi, lab + ": cap centre 215 (R126)")]))
    path = os.path.join(OUT, "look_r11d_stamps.png")
    Image.fromarray(_vcat(rows, 12)).save(path, optimize=True)
    print(path)
    return path


NEXT_CASES = (("STEVENS 1900 M", dict(leg=0, dist_bcd=0x1900), None),
              ("WEEHAWKEN 9999 M", dict(leg=1, dist_bcd=0x9999), None),
              ("STEVENS 8 M, brake zone", dict(leg=0, dist_bcd=0x0008), "brake_zone"))


def _with_next(mode):
    hud2.NEXT_MODE = mode
    hud2.DRIVE_ITEMS = hud2._drive_items()


def next_sheet():
    """docs/s5c/look_r11d_next.png: the strip (rows 0 .. 99) for NEXT_MODE
    0 .. 3 at 1:1 and 2x, three cases each; and one full cruising frame per
    mode (look_r11d_next<k>_cruising.png). The default is put back."""
    views, sts = L.game()
    m = {n: (v, st) for n, c, v, st in L.moments(views, sts)}
    notes = ("0: as 11c", "1: caption above (runs 5 px into the view, 1 px margins)",
             "2: caption below (runs 5 px into the view, 1 px margins)", "3: one baseline, the name at label size")
    keep = hud2.NEXT_MODE
    one, two = [], []
    try:
        for k in range(4):
            _with_next(k)
            for lab, kw, base in NEXT_CASES:
                v, st = m[base or "cruising"]
                img = L.rgb8(L.frame(v.replace(**kw), st))[:100]
                cap = "mode {}; {}".format(notes[k], lab)
                one.append(L._cap(img, cap))
                two.append(L._cap(img.repeat(2, 0).repeat(2, 1), cap))
            v, st = m["cruising"]
            p = os.path.join(OUT, "look_r11d_next{}_cruising.png".format(k))
            Image.fromarray(L._cap(L.rgb8(L.frame(v, st)), "NEXT_MODE " + notes[k])).save(p, optimize=True)
            print(p)
    finally:
        _with_next(keep)
    path = os.path.join(OUT, "look_r11d_next.png")
    Image.fromarray(_vcat([_vcat(one, 6), _vcat(two, 6)], 16)).save(path, optimize=True)
    print(path)
    return path


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("depth", "all"):
        depth_sheet()
    if what == "one":
        frames(sys.argv[2:])
    if what in ("frames", "all"):
        frames()
    if what in ("r11d", "all"):
        stamps_sheet()
        next_sheet()
    if what in ("strip", "all"):
        strip_sheet()
    if what in ("sheets", "all"):
        vs_g()
        lamps_3x()
        type_sheets()
        approach()
