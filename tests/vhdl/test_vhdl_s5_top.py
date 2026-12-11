"""Stage 5a: the whole board under nvc, driven and read only through densha_top's pins,
against the twins (tools/densha/top_drive.py; ruling R63).

Drafted with generative AI (Claude Opus, Stage 5 coder session).

Each run: tb_s5_top plays a Plan's pin lines and records every output pin; here the
record is cut into reset segments and each segment is compared with the twins:
  pixels      dumped frames against the frozen Stage 0 flat renderer (twin0), and each
              dump's first pixel in the predicted cycle
  sync        VGA_VS falls at k*F + VS_FALL; no HS/VS width or period anomaly and no
              colour outside the active area inside a segment
  seven-seg   the change list against sevenseg.scan
  audio       AUD_PWM high cycles per 1,024-cycle period against audio.run / bits
  LEDs        LED[15:0] at k*F + LED_AT against console.leds; LED16_R lit about 1/4 of
              a frame exactly when the twin's red strobe gate is on
  reset       the design's reset falls one cycle before each predicted segment start
Every comparison reports a count of differences and the first one; all must be 0.
Run with -s to see "S5 ..." lines with the nvc time per simulated frame.
"""
import os

import numpy as np
import pytest

import nvc_util
import twin0
import vhdl_harness as VH
from test_vhdl_s2_harness import first_difference

from densha import audio as A
from densha import audio_look as AL
from densha import console as K
from densha import consts as C
from densha import sevenseg as S7
from densha import top_drive as T
from densha.view import View

SRC = nvc_util.SRC
FILES = ([os.path.join(SRC, n) for n in (
    "densha_pkg.vhd", "densha_const_pkg.vhd", "audio_pkg.vhd", "gpu_a_const_pkg.vhd",
    "gpu_b_pkg.vhd", "gpu_c_rom_pkg.vhd", "gpu_d_mems.vhd", "vga_timing.vhd", "bin2bcd.vhd",
    "console_input.vhd", "train_physics.vhd", "game_fsm.vhd", "densha_render.vhd",
    "gpu_e_div.vhd", "gpu_e_div_rz.vhd", "gpu_e_frameseq.vhd", "gpu_e_mul.vhd",
    "gpu_e_trig.vhd", "gpu_f_clip.vhd", "gpu_f_fb.vhd", "gpu_f_pixel.vhd", "gpu_f_setup.vhd",
    "gpu_f_trifetch.vhd", "gpu_f_vertex.vhd", "gpu_g_raster.vhd", "gpu_g_scene.vhd",
    "gpu_h_draw.vhd", "gpu_i_engine.vhd", "gpu_j_core.vhd",
    "gpu_k_hud_a_const_pkg.vhd", "gpu_k_hud_b_pkg.vhd", "gpu_k_hud_c_rom_pkg.vhd",
    "gpu_k_hud_d_mems.vhd", "gpu_k_hud_e_flags.vhd", "gpu_k_hud_f_seq.vhd",
    "gpu_k_hud_g_shape.vhd", "gpu_k_hud_h_text.vhd", "gpu_k_hud_i_lines.vhd",
    "gpu_k_hud_j_state.vhd", "gpu_k_hud_k_stamp.vhd", "gpu_k_hud_l_face.vhd",
    "gpu_k_hud_m_top.vhd", "gpu_k_sky.vhd",
    "gpu_l_scanout.vhd", "gpu_m_video.vhd", "seven_seg_mux.vhd", "audio_pwm.vhd",
    "densha_top.vhd")]
    + [os.path.join(nvc_util.HERE, n) for n in ("sim_clk_wiz_0.vhd", "tb_s5_top.vhd")])
TICK = 1024
QUARTER = T.F >> 2


def run_top(plan, name, files=FILES, generics=None, timeout=1800):
    d = nvc_util.build_dir(name)
    stim = os.path.join(d, "stim.txt")
    plan.write(stim)
    outf = os.path.join(d, "out.txt")
    for f in os.listdir(d):
        if f.startswith("dump") or f == "out.txt":
            os.remove(os.path.join(d, f))
    g = dict(STIM=stim, OUTF=outf, DUMP_PREFIX=os.path.join(d, "dump"))
    g.update(generics or {})
    out, secs, _ = nvc_util.simulate(files, "tb_s5_top", name, g, timeout=timeout)
    rec, dumps = load_run(plan, name)
    return rec, dumps, secs


def load_run(plan, name):
    """The recorded pins of a finished run (build/<name>/out.txt and its dumps)."""
    d = nvc_util.build_dir(name)
    rec = dict((k, []) for k in "S L A V HW VW HP P Z X Y Q".split())
    with open(os.path.join(d, "out.txt")) as f:
        lines = f.read().splitlines()
    assert lines and lines[-1] == "TB_S5_TOP PASS cycles=%d" % plan.end, lines[-1:]
    for l in lines[:-1]:
        w = l.split()
        rec[w[0]].append(tuple(int(x, 16) if w[0] == "Z" and i == 2 else int(x)
                               for i, x in enumerate(w[1:], 1)))
    dumps = {}
    for k, _ in rec["P"]:
        dumps[k] = VH.read_dump(os.path.join(d, "dump%d.rgb12" % k))
    return rec, dumps


def state_at(changes, a, initial):
    """The value of a change list [(A, v...)] after edge a."""
    v = initial
    for c in changes:
        if c[0] <= a:
            v = c[1:]
        else:
            break
    return v


def highs_per_period(changes, e0, periods):
    """AUD_PWM released ('H') cycles in each 1,024-cycle period from e0."""
    t = np.array([c[0] for c in changes] + [e0 + periods * TICK + 1], dtype=np.int64)
    lv = np.array([c[1] for c in changes] + [0], dtype=np.int64)
    # cumulative high cycles up to (not including) cycle x
    seg_len = np.diff(t)
    cum = np.concatenate([[0], np.cumsum(seg_len * lv[:-1])])

    def H(x):
        i = np.searchsorted(t, x, side="right") - 1
        return cum[i] + (x - t[i]) * lv[i]
    edges = e0 + np.arange(periods + 1, dtype=np.int64) * TICK
    h = np.array([H(int(x)) for x in edges])
    return list(np.diff(h).astype(int))


def compare(plan, rec, dumps, pictures=None, tail=0):
    """{check: (differing, total, first)} over every segment of the plan. `pictures`
    (Stage 5b) gives the reference frames {"f<k>": frame} for the plan's dumps; the
    default is the frozen flat renderer (twin0) on each dump's view. `tail`: the
    picture's and the syncs' cycles past the flat build's (the 3D build's HUD,
    top_drive.HUD_TAIL)."""
    res = {}

    def put(key, bad, total, first):
        b0, t0, f0 = res.get(key, (0, 0, None))
        res[key] = (b0 + bad, t0 + total, f0 or first)

    spans = [(s.e0, s.e0 + s.n - 1) for s in plan.segs]

    def inside(lo, hi):
        return any(a <= lo and hi <= b for a, b in spans)

    # reset: the design's rst falls in cycle e0 - 1 of every planned segment
    falls = [x[0] for x in rec["X"]]
    want = [s.e0 - 1 for s in plan.segs]
    miss = [w for w in want if w not in falls]
    put("reset", len(miss), len(want), miss and "rst falls {} want {}".format(falls[:8], want))
    for si, s in enumerate(plan.segs):
        e0, n = s.e0, s.n
        last = e0 + n - 1
        recs = [r for r in s.recs if r.done + 1 < n]
        # VS falls
        vs = [v[0] - e0 for v in rec["V"] if e0 <= v[0] <= last]
        wv = [k * T.F + T.VS_FALL + tail for k in range(len(s.recs) + 1)
              if k * T.F + T.VS_FALL + tail < n]
        bad, first = first_difference(wv, vs, "seg %d VS fall" % si)
        put("vga_sync", bad, len(wv), first)
        # LEDs
        bad, firstl = 0, None
        for r in recs:
            g = state_at(rec["L"], e0 + r.frame * T.F + T.LED_AT, (None,))[0]
            if g != r.led:
                bad += 1
                firstl = firstl or "seg %d frame %d LED %r want %r" % (si, r.frame, g, r.led)
        put("leds", bad, len(recs), firstl)
        # LED16/17 red: Q lines are counts since the previous F mark
        q = dict((a, cnt) for a, cnt in rec["Q"])
        bad, firstq, total = 0, None, 0
        for r in recs:
            a = e0 + (r.frame + 1) * T.F
            if a not in q or r.frame + 1 >= len(s.recs):
                continue
            blink = (T.fctr(r.frame) >> 2) & 1
            g_in = K.rgb_gate(r.snap, r.ctl_in.strobe_en, blink)
            g_out = K.rgb_gate(r.snap, r.out.ctl.strobe_en, blink)
            if g_in != g_out:
                continue
            total += 1
            ok = (q[a] == 0) if not g_out else abs(q[a] - QUARTER) <= 64
            if not ok:
                bad += 1
                firstq = firstq or "seg %d frame %d LED16_R lit %d gate %d" % (si, r.frame, q[a], g_out)
        put("rgb_leds", bad, total, firstq)
        # seven-segment
        stim = [(0, View())] + [(r.done + 1, r.out.view) for r in recs]
        want7 = S7.scan(stim, n)
        got7 = [(c[0] - e0,) + c[1:] for c in rec["S"] if e0 <= c[0] <= last]
        dark = state_at(rec["S"], e0 - 1, (None,))
        if dark != S7.DARK:
            put("sevenseg", 1, 1, "seg %d not dark before its start: %r" % (si, dark))
        bad, first = first_difference(want7, got7, "seg %d change" % si)
        put("sevenseg", bad, len(want7), first)
        # audio
        astim = [(0, A.SND_ZERO)] + [(r.done + 1, AL.to_audio_snd(r.out.snd)) for r in recs]
        samples = A.run(astim, n, TICK)[0]
        wanta = [min(x, TICK) for x in A.bits(samples, TICK)]
        init = state_at(rec["A"], e0 - 1, (1,))
        ch = [(e0 - 1, init[0])] + [c for c in rec["A"] if e0 <= c[0] <= last]
        gota = highs_per_period(ch, e0, len(wanta))
        bad, first = first_difference(wanta, gota, "seg %d audio period" % si)
        put("audio", bad, len(wanta), first)
    # sync and colour anomalies inside a segment
    an = [("HW", a, w) for a, w in rec["HW"]] + [("VW", a, w) for a, w in rec["VW"]] \
        + [("HP", a, p) for a, p in rec["HP"]]
    bad = [x for x in an if inside(x[1] - x[2], x[1])]
    put("vga_sync", len(bad), len(rec["V"]), bad[:1] or None)
    # the tb drops its picture tracking when it moves a reset or lock pin, which the
    # design sees RESET_EDGES cycles later: colour checks stop there
    bz = [z for z in rec["Z"] if any(a <= z[0] <= b - T.RESET_EDGES for a, b in spans)]
    put("vga_blank", len(bz), sum(b - T.RESET_EDGES - a + 1 for a, b in spans), bz[:1] or None)
    # pixels
    if pictures is None:
        views = {}
        for a, k, si, frame in plan.dumps:
            views["f%d" % k] = plan.segs[si].recs[frame].out.view
        frames, _ = twin0.render_many(views, tag="s5")
    else:
        frames = pictures(plan)
    for a, k, si, frame in plan.dumps:
        s = plan.segs[si]
        p = [x for x in rec["P"] if x[0] == k]
        want_at = s.e0 + frame * T.F + T.FIRST_PIXEL + tail
        if not p or p[0][1] != want_at:
            put("pixels", 1, 1, "dump %d first pixel at %r, want %d" % (k, p, want_at))
            continue
        nbad, first = VH.compare(frames["f%d" % k], dumps[k])
        put("pixels", nbad, C.H_ACTIVE * C.V_ACTIVE, first and ("dump %d" % k, first))
    return res, frames


def report(name, plan, res, secs):
    nfr = (plan.end + 1) / float(T.F)
    print("\nS5 {}: {:.1f} frames simulated, nvc {:.1f} s, {:.2f} s per frame".format(
        name, nfr, secs, secs / nfr))
    for k in sorted(res):
        bad, total, first = res[k]
        print("  {:10s} {} of {} differ{}".format(k, bad, total, "" if not bad else "; first: %s" % (first,)))


CHECKS = ("audio", "leds", "pixels", "reset", "rgb_leds", "sevenseg", "vga_blank", "vga_sync")


def assert_clean(res):
    """Every check ran and compared something (R66 item 9), and none differed."""
    assert sorted(res) == sorted(CHECKS), sorted(res)
    empty = [k for k, v in res.items() if v[1] <= 0]
    assert not empty, "compared nothing: {}".format(empty)
    bad = dict((k, v) for k, v in res.items() if v[0])
    assert not bad, "differences: {}".format(bad)


def test_assert_clean_rejects_a_check_that_compared_nothing():
    full = dict((k, (0, 5, None)) for k in CHECKS)
    assert_clean(full)
    for k in CHECKS:
        with pytest.raises(AssertionError):
            assert_clean(dict(full, **{k: (0, 0, None)}))
    with pytest.raises(AssertionError):
        assert_clean(dict((k, v) for k, v in full.items() if k != "rgb_leds"))


@pytest.mark.nvc
def test_s5_early_run():
    """Power-on with the switches anywhere and BTNC held, the park posture, the start
    press, into the departure: 12 frames through the pins, every output against the twin."""
    plan = T.early_plan()
    rec, dumps, secs = run_top(plan, "s5_early")
    res, _ = compare(plan, rec, dumps)
    report("early", plan, res, secs)
    assert_clean(res)
    modes = [int(r.gst.mode) for r in plan.segs[0].recs]
    assert modes[:4] == [0, 0, 0, 0] and modes[4] == 1     # held BTNC did not start it


GATE = bool(os.environ.get("S5_GATE"))
LOOK = os.path.join(nvc_util.PROJECT, "docs", "s5")


@pytest.mark.nvc
def test_s5_lock_never():
    """The MMCM never locks: two frames with the design held in reset. No sync, LEDs
    dark, display dark, the audio pin released (never driven, never high)."""
    plan = T.lock_never_plan()
    rec, _, secs = run_top(plan, "s5_lock_never")
    print("\nS5 lock_never: nvc %.1f s" % secs)
    assert rec["X"] == [] and rec["V"] == [] and rec["P"] == []
    assert rec["Z"] == [] and rec["HW"] == [] and rec["VW"] == [] and rec["HP"] == []
    assert [l[1] for l in rec["L"]] == [0]
    assert [l[1:] for l in rec["S"]] == [S7.DARK]
    assert [l[1] for l in rec["A"]] == [1]


@pytest.mark.nvc
@pytest.mark.skipif(not GATE, reason="gate only: set S5_GATE=1")
def test_s5_lock_drop():
    """Lock lost for 50 cycles in the departure: the board restarts from reset on the
    relock and the new segment equals a fresh twin."""
    plan = T.lock_drop_plan()
    rec, dumps, secs = run_top(plan, "s5_lock_drop")
    res, _ = compare(plan, rec, dumps)
    report("lock_drop", plan, res, secs)
    assert_clean(res)


@pytest.mark.nvc
@pytest.mark.skipif(not GATE, reason="gate only: set S5_GATE=1")
def test_s5_full_sequence():
    """About 149 frames: power-on, the start, the 120-frame departure, driving with the
    horn, a skipped brake switch and the emergency brake, CPU_RESETN pressed mid-run and
    released with three bounces, and seven frames from the new start."""
    plan = T.full_plan()
    rec, dumps, secs = run_top(plan, "s5_full")
    res, frames = compare(plan, rec, dumps)
    report("full", plan, res, secs)
    if os.environ.get("S5_LOOK"):
        pairs = []
        for a, k, si, frame in plan.dumps:
            v = plan.segs[si].recs[frame].out.view
            pairs.append(("segment %d frame %d (%s)" % (si, frame, v.mode.name), dumps[k],
                          frames["f%d" % k]))
        print("look:", T.look_sheet(pairs, os.path.join(LOOK, "pins_vs_twin.png")))
    assert_clean(res)
