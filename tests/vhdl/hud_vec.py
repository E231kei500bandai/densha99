"""Stage 5c build phase helpers: run nvc on the HUD (src/gpu_k_hud_*) and
compare with the twin's hardware model (tools/densha/gpu/hudhw.py, hudseq.py).

Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session); starting
point: tests/vhdl/gpu1b_vec.py (the build directories, the warning rule).
"""
import functools
import os
import sys

import nvc_util

HERE = nvc_util.HERE
PROJECT = nvc_util.PROJECT
SRC = nvc_util.SRC
for p in (os.path.join(PROJECT, "tools"), os.path.join(PROJECT, "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

HUD_FRAME = ["densha_pkg.vhd", "densha_const_pkg.vhd", "gpu_k_hud_a_const_pkg.vhd", "gpu_k_hud_b_pkg.vhd",
             "gpu_k_hud_c_rom_pkg.vhd", "gpu_k_hud_d_mems.vhd", "gpu_k_hud_e_flags.vhd", "gpu_k_hud_f_seq.vhd",
             "gpu_k_hud_g_shape.vhd", "gpu_k_hud_h_text.vhd", "gpu_k_hud_i_lines.vhd"]


def src(names):
    return [os.path.join(SRC, n) for n in names]


def tb(name):
    return os.path.join(HERE, name)


@functools.lru_cache(maxsize=None)
def game():
    import s5c_look as L
    return L.game()


def moments():
    """(name, view, state) of every look moment (a settled state where the
    look has none)."""
    import s5c_look as L
    from densha.gpu import hud2
    views, sts = game()
    return [(n, v, s if s is not None else hud2.settle(v)) for n, _, v, s in L.moments(views, sts)]


def write_cases(d, cases):
    """The view and the HUD state of each case, as tb_gpu_hud_lines reads them."""
    import vhdl_harness as VH
    for k, (v, st) in enumerate(cases):
        VH.write_view(v, os.path.join(d, "view{}".format(k)))
        with open(os.path.join(d, "state{}".format(k)), "w") as f:
            f.write("{} {} {} {} {} 1\n".format(st.m, st.nd, st.ban, st.bt, st.rt))


def run_lines(name, cases):
    """tb_gpu_hud_lines over whole frames; returns ([per view {"seq": clocks,
    "rows": {y: {"clk": (shape, text), "px": {x: (s_on, s_col, t_code, t_col,
    t_over)}}}}], nvc seconds)."""
    d = nvc_util.build_dir(name)
    write_cases(d, cases)
    dump = os.path.join(d, "dump.txt")
    out, secs, _ = nvc_util.simulate(src(HUD_FRAME) + [tb("tb_util_pkg.vhd"), tb("tb_gpu_hud_lines.vhd")],
                                     "tb_gpu_hud_lines", name,
                                     {"VIEWS": os.path.join(d, "view"), "STATES": os.path.join(d, "state"),
                                      "NVIEWS": len(cases), "DUMP": dump})
    line = [ln for ln in out.splitlines() if ln.startswith("TB_GPU_HUD_LINES ")]
    assert line and " PASS" in line[0] and "overrun=0" in line[0], out[-3000:]
    views = []
    cur = None
    with open(dump) as f:
        for ln in f:
            p = ln.split()
            if p[0] == "V":
                views.append({"seq": int(p[2]), "rows": {}})
            elif p[0] == "R":
                cur = views[-1]["rows"].setdefault(int(p[1]), {"clk": (int(p[2]), int(p[3])), "px": {}})
            elif p[0] == "P":
                cur["px"][int(p[1])] = tuple(int(x) for x in p[2:7])
    assert len(views) == len(cases)
    return views, secs


def lines_twin(view, st, y, fs=None):
    """The model's row y: ({x: (s_on, s_col, t_code, t_col, t_over)} where
    either buffer draws, (shape clocks, text clocks))."""
    from densha.gpu import hudhw, hudseq
    fs = fs if fs is not None else hudseq.to_frame(view, st, True)
    scol, son, sclk = hudhw.shape_line(y, fs.shapes)
    tl = hudhw.text_line(y, fs)
    px = {}
    for x in range(800):
        if son[x] or tl.code[x]:
            px[x] = (int(son[x]), int(scol[x]) if son[x] else 0, int(tl.code[x]),
                     int(tl.col[x]) if tl.code[x] else 0, int(tl.layer[x] == hudhw.LAYER_OVER))
    return px, (sclk, tl.clocks)


def compare_lines(cases, views):
    """Rows where the VHDL's buffers or clocks differ from the model's:
    [(case, row, what, first difference)], and the worst clocks seen."""
    from densha.gpu import hudseq
    bad = []
    worst = [0, 0, 0]
    for k, (v, st) in enumerate(cases):
        tb_, _ = hudseq.frame_tables(v, st, True)
        worst[2] = max(worst[2], views[k]["seq"])
        if views[k]["seq"] != tb_.clocks:
            bad.append((k, -1, "seq clocks", (views[k]["seq"], tb_.clocks)))
        fs = hudseq.to_frame(v, st, True)
        for y in range(600):
            want, wclk = lines_twin(v, st, y, fs)
            got = views[k]["rows"][y]
            worst[0] = max(worst[0], got["clk"][0])
            worst[1] = max(worst[1], got["clk"][1])
            if got["px"] != want:
                xs = sorted(x for x in set(got["px"]) | set(want) if got["px"].get(x) != want.get(x))
                bad.append((k, y, "pixels", (xs[0], got["px"].get(xs[0]), want.get(xs[0]))))
            elif got["clk"] != wclk:
                bad.append((k, y, "clocks", (got["clk"], wclk)))
    return bad, worst


# ------------------------------------------------------------------ M3: the face
HUD_FACE = HUD_FRAME + ["gpu_k_hud_k_stamp.vhd", "gpu_k_hud_l_face.vhd"]


def base_pattern():
    """tb_gpu_hud_face's base picture: (x * 37 + y * 1173 + (x ^ y) * 256) & 0xFFF."""
    import numpy as np
    x = np.arange(800, dtype=np.int64)[None, :]
    y = np.arange(600, dtype=np.int64)[:, None]
    return (x * 37 + y * 1173 + (x ^ y) * 256) & 0xFFF


def run_face(name, cases):
    """tb_gpu_hud_face over whole frames: ([600 x 800 array a view], nvc seconds);
    run_face.zk[k][y]: the stamp's ink cycles on the line before row y (row y + 3's)."""
    import numpy as np
    d = nvc_util.build_dir(name)
    write_cases(d, cases)
    dump = os.path.join(d, "dump.txt")
    out, secs, _ = nvc_util.simulate(src(HUD_FACE) + [tb("tb_util_pkg.vhd"), tb("tb_gpu_hud_face.vhd")],
                                     "tb_gpu_hud_face", name,
                                     {"VIEWS": os.path.join(d, "view"), "STATES": os.path.join(d, "state"),
                                      "NVIEWS": len(cases), "DUMP": dump},
                                     timeout=600 + 240 * len(cases))   # ~100 s a frame unloaded
    line = [ln for ln in out.splitlines() if ln.startswith("TB_GPU_HUD_FACE ")]
    assert line and " PASS" in line[0] and "overrun=0" in line[0], out[-3000:]
    frames = []
    run_face.zk = []
    with open(dump) as f:
        for ln in f:
            p = ln.split()
            if p[0] == "V":
                frames.append(np.zeros((600, 800), dtype=np.int64))
                run_face.zk.append({})
            else:
                run_face.zk[-1][int(p[0])] = int(p[1])
                frames[-1][int(p[0])] = [int(v) for v in p[2:]]
    assert len(frames) == len(cases)
    return frames, secs


def face_twin(view, st, stamp=True):
    """The model's face over base_pattern(): hudhw.face_row on every row."""
    import numpy as np
    from densha import render
    from densha.gpu import hudhw, hudseq
    fs = hudseq.to_frame(view, st, True)
    flash = render.frame_setup(view).flash
    base = base_pattern()
    return np.stack([hudhw.face_row(y, fs, base[y], flash, stamp) for y in range(600)])


def compare_face(cases, frames, stamp=True, zk=None):
    """[(case, row, first column, got, want)] where the VHDL's face differs, and
    (with zk, run_face.zk) rows where the stamp's ink cycles differ from
    hudhw.z_ink_clocks."""
    import numpy as np
    from densha.gpu import hudhw, hudseq
    bad = []
    for k, (v, st) in enumerate(cases):
        want = face_twin(v, st, stamp)
        diff = np.nonzero(frames[k] != want)
        if len(diff[0]):
            y, x = int(diff[0][0]), int(diff[1][0])
            bad.append((k, y, x, int(frames[k][y, x]), int(want[y, x]), len(diff[0])))
        if zk is not None:
            zr = hudseq.to_frame(v, st, True).zruns
            for y in range(4, 597):
                w = hudhw.z_ink_clocks(y + 3, zr)
                if zk[k][y] != w:
                    bad.append((k, y, "zk", zk[k][y], w))
                    break
    return bad


# ------------------------------------------------------------------ M3: the picture
def video_twin(view, frames=2):
    """What gpu_video with G_HUD2 shows for `view` held from reset: frame 0 over an
    empty buffer (the sky alone), frame k >= 1 over the engine's picture of the
    view, each with the HUD state after k + 1 steps (hud2.compose)."""
    from densha.gpu import consts as G
    from densha.gpu import engine as E
    from densha.gpu import hud2
    from densha.gpu import raster as R
    st = hud2.RESET
    pair = E.FramePair()
    out = []
    for k in range(frames):
        st = hud2.step(st, view)
        if k == 0:
            buf = R.Buffers()
        else:
            if k == 1:
                pair.draw(view, G.LOOK_DEFAULT)
                pair.swap()
            buf = pair.bufs[pair.front]
        out.append(hud2.compose(buf, view, G.LOOK_DEFAULT, hud_state=st))
    return out
