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
    rec = {"J": [], "JD": [], "W": [], "FV": [], "RX": []}
    with open(os.path.join(nvc_util.build_dir(name), "out3d.txt")) as f:
        for l in f.read().splitlines():
            w = l.split()
            v = tuple(int(x) for x in w[1:])
            rec[w[0]].append(v[0] if len(v) == 1 else v)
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
    # in reset (after its first cycle) the engine is idle, writes nothing and clears nothing
    held = sum(1 for _ in got["RX"])
    return {"engine": (bad + held, total, first or (got["RX"][:2] or None))}


def run3d(plan, name, files=None, rerun=True, timeout=3 * 3600, generics=None):
    """Simulate the plan in the 3D build (or, rerun False, re-compare the output a
    previous run left in build/<name>/) and compare everything. The testbench's default
    is the engine's memories in their one-array simulation form (G_FLAT true); generics
    {"G_FLAT": "false"} asks for the block form the board is built with."""
    d = nvc_util.build_dir(name)
    g = dict(G3D, OUTF3D=os.path.join(d, "out3d.txt"))
    g.update(generics or {})
    if rerun:
        rec, dumps, secs = S5.run_top(plan, name, files=files or S5.FILES, generics=g, timeout=timeout)
    else:
        rec, dumps = S5.load_run(plan, name)
        secs = float("nan")
    res, _ = S5.compare(plan, rec, dumps, pictures=pictures3d, tail=T.HUD_TAIL)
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


@pytest.mark.nvc
@pytest.mark.skipif(not GATE, reason="gate only: the 16-frame 3D run on the block form of "
                                     "the memories (S5_GATE=1)")
def test_s5b_early_run_3d_block_memories():
    """Ruling R76 (4): every other 3D pin-level run uses the memories' simulation form
    (tb_s5_top's G_FLAT true). This one is the shipped form, G_3D true and G_FLAT false
    (the frame buffers and ROMs as their block-RAM-shaped entities): the same 16 frames,
    every frame, engine event and pin compared as in the Early Run."""
    res, _ = run3d(early3d_plan(), "s5b_early3d_block", generics={"G_FLAT": "false"},
                   timeout=3 * 3600)
    assert_clean3d(res)


# ------------------------------------------------------------------ M3: off the booked path
@pytest.mark.nvc
@pytest.mark.skipif(not GATE, reason="gate only: about 2 minutes (S5_GATE=1)")
def test_s5b_lock_never_3d():
    """The MMCM never locks: two frames with the 3D build held in reset. No pin moves
    (as Stage 5a), and the engine never starts a job, writes or clears."""
    plan = T.lock_never_plan()
    d = nvc_util.build_dir("s5b_lock_never")
    rec, _, secs = S5.run_top(plan, "s5b_lock_never",
                              generics=dict(G3D, OUTF3D=os.path.join(d, "out3d.txt")))
    print("\nS5 s5b_lock_never: nvc %.1f s" % secs)
    assert rec["X"] == [] and rec["V"] == [] and rec["P"] == [] and rec["Z"] == []
    pr = load_probe("s5b_lock_never")
    assert pr["J"] == [] and pr["JD"] == [] and pr["W"] == [] and pr["RX"] == [], pr


@pytest.mark.nvc
@pytest.mark.skipif(not GATE, reason="gate only: about 50 s of nvc per 3D frame (S5_GATE=1)")
def test_s5b_lock_drop_3d():
    """Lock lost for 50 cycles 300,000 cycles into frame 3's job (mid-job): while reset
    is held the engine is idle, writes no pixel and clears nothing; after the relock the
    first tick starts a fresh job with no swap and front_valid low, and every pin of
    the new segment equals a fresh twin."""
    plan = T.lock_drop_plan()
    s = plan.segs[0]
    drop = [a for a, tag, v in plan.pins if tag == "L" and v == 1][0]
    k = (drop - s.e0) // T.F
    off = drop - s.e0 - k * T.F
    views = [r.out.view for r in s.recs]
    _, cycles, _ = T3.sequence(views[:k + 1])
    assert 0 < off < cycles[k], "the drop is not inside a job"
    res, _ = run3d(plan, "s5b_lock_drop")
    assert_clean3d(res)


# ------------------------------------------------------------------ M5: the full sequence in 3D
FULL = bool(os.environ.get("S5B_FULL"))
RECOMPARE = bool(os.environ.get("S5B_RECOMPARE"))
LOOK3D = os.path.join(nvc_util.PROJECT, "docs", "s5b", "pins3d_vs_twin.png")


def full3d_plan():
    """Stage 5a's full sequence (about 149 frames) in the 3D build, dumping the departure
    (frames 0, 3, 6, 30, 70), every whole frame while the train starts (124..140), and
    the seven frames after CPU_RESETN (segment 1, 0..6)."""
    p = T.full_plan()
    p.dumps = []
    for si, ks in ((0, [0, 3, 6, 30, 70] + list(range(124, 141))), (1, list(range(7)))):
        for k in ks:
            p.dumps.append((p.segs[si].e0 + k * T.F, len(p.dumps), si, k))
    return p


@pytest.mark.nvc
@pytest.mark.skipif(not (FULL or RECOMPARE),
                    reason="once, at the gate: about 2 h 20 min of nvc (S5B_FULL=1); "
                           "S5B_RECOMPARE=1 re-compares the saved output in "
                           "tests/vhdl/build/s5b_full3d")
def test_s5b_full_sequence_3d():
    """M5: the whole Stage 5a sequence through the pins in 3D. The train starts moving
    at frame 126, so frames 127..140 are where a picture one frame late would differ
    (by 7,000 to 21,000 pixels each, measured on the twin); every dumped frame, every
    engine event, and every other pin against the twins. S5_LOOK=1 also writes
    docs/s5b/pins3d_vs_twin.png."""
    plan = full3d_plan()
    # about 149 frames at 56 s before Stage 5c, 100 to 220 s with the HUD (by load)
    res, _ = run3d(plan, "s5b_full3d", rerun=not RECOMPARE, timeout=12 * 3600)
    if os.environ.get("S5_LOOK"):
        rec, dumps = S5.load_run(plan, "s5b_full3d")
        want = pictures3d(plan)
        rows = []
        for si, k, label in ((0, 30, "departure, shutter opening"),
                             (0, 130, "the train starting: picture at pos 2 mm"),
                             (0, 136, "picture at pos 10 mm"),
                             (1, 0, "after CPU RESET: calibration, no picture yet")):
            n = [x[1] for x in plan.dumps if x[2] == si and x[3] == k][0]
            rows.append(("segment {} frame {}: {}".format(si, k, label), dumps[n], want["f%d" % n]))
        print("look:", T3.look_sheet3d(rows, LOOK3D))
    assert_clean3d(res)
