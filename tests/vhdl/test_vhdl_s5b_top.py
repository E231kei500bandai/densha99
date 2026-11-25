"""Stage 5b: densha_top with gpu_video, the 3D picture (ruling R73).

Drafted with generative AI (Claude Opus, Coder99 session).

M1: build.tcl's source list analyses under nvc in its own order, and the top
elaborates in both builds (G_3D true and false). The flat build's pins are the Stage 5a
tests (tests/vhdl/test_vhdl_s5_top.py, tb_s5_top's default G_3D false).
"""
import os
import re

import pytest

import nvc_util
import test_vhdl_s5_top as S5

ROOT = os.path.dirname(nvc_util.SRC)
BUILD = os.path.join(ROOT, "scripts", "build.tcl")


def build_sources():
    with open(BUILD) as f:
        m = re.search(r"set sources \{(.*?)\}", f.read(), re.S)
    return [os.path.join(ROOT, p) for p in m.group(1).split()]


@pytest.mark.nvc
def test_build_order_analyses():
    """Vivado reads the files in this order; nvc must accept the same order (each unit
    analysed after everything it uses). The clock wrapper (src/xilinx/) needs Xilinx's
    UNISIM library, which nvc has not, so the simulation stand-in takes its place."""
    files, stand_in = [], os.path.join(nvc_util.HERE, "sim_clk_wiz_0.vhd")
    for f in build_sources():
        if os.sep + "xilinx" + os.sep in f:
            if stand_in not in files:
                files.append(stand_in)
        else:
            files.append(f)
    assert files[-1].endswith("densha_top.vhd") and stand_in in files
    nvc_util.analyse(files, "s5b_order")


def _elaborate(name, g3d):
    d, _ = nvc_util.analyse(S5.FILES, name)
    work = os.path.join(d, "work")
    gen = ["-gSTIM=x", "-gOUTF=x", "-gDUMP_PREFIX=x", "-gG_3D={}".format(g3d)]
    rc, out, _ = nvc_util._run([nvc_util.NVC, nvc_util.STD, "--work=work:" + work, "-e"] + gen
                               + ["tb_s5_top"], d, 600)
    assert rc == 0, out[-4000:]


@pytest.mark.nvc
@pytest.mark.parametrize("g3d", ["true", "false"])
def test_top_elaborates_in_both_builds(g3d):
    _elaborate("s5b_elab_" + g3d, g3d)


def test_system_simulation_defaults_to_the_flat_build():
    """The Stage 5a pin tests keep testing the flat picture through the new top; the 3D
    runs ask for G_3D true by name."""
    with open(os.path.join(nvc_util.HERE, "tb_s5_top.vhd")) as f:
        text = f.read()
    assert re.search(r"G_3D\s*:\s*boolean\s*:=\s*false", text)
    assert re.search(r"G_FLAT\s*:\s*boolean\s*:=\s*true", text)
    assert "generic map (G_3D => G_3D, G_FLAT => G_FLAT)" in text


# ------------------------------------------------------------------ M2: the 3D Early Run
from densha import top3d as T3  # noqa: E402
from densha import top_drive as T  # noqa: E402

GATE = bool(os.environ.get("S5_GATE"))
G3D = {"G_3D": "true"}


def early3d_plan(frames=16):
    """Power-on, the start press, into the departure, with every frame dumped: the 3D view
    is hidden in calibration (frames 0..3) and opens behind the departure shutter."""
    p = T.early_plan(frames)
    e0 = p.segs[0].e0
    p.dumps = [(e0 + k * T.F, k, 0, k) for k in range(frames)]
    return p


def seg_frames(s):
    """The ticks k of a segment that the run reaches (e0 + k*F within its n edges)."""
    return [k for k in range(len(s.recs)) if k * T.F < s.n]


def pictures3d(plan):
    out = {}
    for si, s in enumerate(plan.segs):
        ks = [frame for _, _, sj, frame in plan.dumps if sj == si]
        if not ks:
            continue
        views = [r.out.view for r in s.recs[:max(ks) + 1]]
        fr = T3.frames(views, ks)
        for _, k, sj, frame in plan.dumps:
            if sj == si:
                out["f%d" % k] = fr[frame]
    return out


def load_probe(name):
    rec = {"J": [], "JD": [], "W": [], "FV": []}
    with open(os.path.join(nvc_util.build_dir(name), "out3d.txt")) as f:
        for l in f.read().splitlines():
            w = l.split()
            rec[w[0]].append(int(w[1]) if w[0] != "FV" else (int(w[1]), int(w[2])))
    return rec


def compare_probe(plan, got):
    """{"engine": (differing, total, first)}: every job start, job done, swap and
    front_valid at a tick, against top3d.probes per segment."""
    bad, total, first = 0, 0, None
    for si, s in enumerate(plan.segs):
        last = s.e0 + s.n - 1
        views = [r.out.view for r in s.recs[:len(seg_frames(s))]]
        want = T3.probes(views, s.e0)
        for key in ("J", "JD", "W", "FV"):
            w = [x for x in want[key] if (x[0] if key == "FV" else x) <= last]
            g = [x for x in got[key] if s.e0 <= (x[0] if key == "FV" else x) <= last]
            total += len(w)
            if w != g:
                n = sum(1 for a, b in zip(w, g) if a != b) + abs(len(w) - len(g))
                bad += n
                first = first or "seg {} {}: want {} got {}".format(si, key, w[:4], g[:4])
    return {"engine": (bad, total, first)}


def run3d(plan, name):
    d = nvc_util.build_dir(name)
    g = dict(G3D, OUTF3D=os.path.join(d, "out3d.txt"))
    rec, dumps, secs = S5.run_top(plan, name, generics=g)
    res, _ = S5.compare(plan, rec, dumps, pictures=pictures3d)
    res.update(compare_probe(plan, load_probe(name)))
    S5.report(name, plan, res, secs)
    return res, secs


def assert_clean3d(res):
    engine = res.pop("engine")
    assert engine[1] > 0 and engine[0] == 0, engine
    S5.assert_clean(res)


@pytest.mark.nvc
@pytest.mark.skipif(not GATE, reason="gate only: about 50 s of nvc per 3D frame (S5_GATE=1)")
def test_s5b_early_run_3d():
    """M2, the Early Run: 16 frames through the pins with the 3D picture, every frame
    against the engine twin behind the game twins, the engine's control against
    top3d.probes, and every other pin as in Stage 5a."""
    res, _ = run3d(early3d_plan(), "s5b_early3d")
    assert_clean3d(res)
