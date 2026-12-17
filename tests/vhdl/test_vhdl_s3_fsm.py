"""Stage 3 under nvc: game_fsm alone on the rule cases of tests/test_s3_rules.py.

Drafted with generative AI (Claude Opus, Stage 3 coder session).

The cases are concatenated, with a reset between them, into a few stimulus files
for tests/vhdl/tb_s3_fsm.vhd. Every record must equal the twin's
(tools/densha/game_cases.py run_twin), cycles included; the tier, on-time, ATS and
time-over boundaries are also checked on the VHDL's own records against the hand
values the twin tests use.
"""
import os
import re
import sys

import pytest

import nvc_util
from test_vhdl_s2_harness import PKGS, assert_same, src, tb

from densha import consts as C
from densha import game_cases as GC
from densha.view import Banner, Mode, FIELDS

sys.path.insert(0, os.path.dirname(nvc_util.HERE))      # tests/, for the rule cases
import test_s3_rules as R                               # noqa: E402

F_MODE, F_SCORE, F_BANNER, F_TIME = 0, 22, 23, 20
OFF = 6                                                 # "O", n, four controls
PERIOD = 48


def concat(cases):
    """One Seq of (name, seq) cases, each after a reset; returns (seq, {name: (start, end)})."""
    out = GC.Seq()
    where = {}
    for name, s in cases:
        out.reset()
        start = len(out.items)
        out.items.extend(s.items)
        where[name] = (start, len(out.items))
    return out, where


def run_fsm(seq, name):
    d = nvc_util.build_dir(name)
    stim = os.path.join(d, "stim.txt")
    GC.write_stim(seq, stim)
    outf = os.path.join(d, "out.txt")
    if os.path.exists(outf):
        os.remove(outf)
    files = PKGS + src("bin2bcd.vhd", "game_fsm.vhd") + tb("tb_s3_fsm.vhd")
    out, secs, _ = nvc_util.simulate(files, "tb_s3_fsm", name,
                                     generics=dict(STIM=stim, OUTF=outf, PERIOD=PERIOD))
    m = re.search(r"TB_S3_FSM PASS items=(\d+) max_cycles=(\d+)", out)
    assert m, out[-2000:]
    recs = []
    with open(outf) as f:
        for line in f:
            t = line.split()
            recs.append(tuple([t[0]] + [int(x) for x in t[1:]]))
    return recs, int(m.group(2)), secs


def check(seq, name):
    recs, max_cyc, secs = run_fsm(seq, name)
    want = GC.run_twin(seq)
    assert_same(want, recs, "item")
    print("\n{}: {} items, max {} cycles, {:.1f} s".format(name, len(recs), max_cyc, secs))
    return recs, max_cyc


def last(recs, where, name):
    return recs[where[name][1] - 1]


def unit_cases():
    cases = []
    for e, banner, pts in R.TIERS:
        cases.append(("tier%d" % e, R.judged(e)))
    for e in (29_999, 30_000):                            # R145: no buffer; the latch
        s = R.leg1_seq()
        s.i(sw=0, vel=5000, pos=R.STOP1 + e).i(sw=0, vel=5000, pos=R.STOP1 + e)
        cases.append(("buffer%d" % e, s))
    cases.append(("eb", R.judged(0, sw=R.EB)))
    for vel in (R.G_OVR - 1, R.G_OVR, R.G_ATS - 1, R.G_ATS):
        cases.append(("green%d" % vel, GC.Seq().to_run().i(sw=0, vel=vel, pos=1000)))
    for vel in (R.C_OVR - 1, R.C_OVR, R.C_ATS - 1, R.C_ATS):           # R140: on a curve
        for pos in (458_751, 458_752, 655_359, 655_360):
            cases.append(("curve%d_%d" % (vel, pos), GC.Seq().to_run().i(sw=0, vel=vel, pos=pos)))
    for pos in (1_469_471, 1_469_472, 1_769_471, 1_769_472, 1_900_543, 1_900_544):
        cases.append(("warn%d" % pos, GC.Seq().to_run().i(sw=0, pos=pos)))
    for vel in (R.Y_OVR - 1, R.Y_OVR):
        s = GC.Seq().to_run().i(sw=0, vel=vel, pos=R.STOP0 - 150_001)
        cases.append(("zone%d" % vel, s.i(sw=0, vel=vel, pos=R.STOP0 - 150_000)))
    for vel in (R.Y_ATS - 1, R.Y_ATS):
        s = GC.Seq().to_run().i(sw=0, vel=R.Y_OVR - 1, pos=R.STOP0 - 150_000)
        cases.append(("inzone%d" % vel, s.i(sw=0, vel=vel, pos=R.STOP0 - 140_000)))
    for e in (-40, 300, 309, 310, -2000, 2000, -2001, 0, 9, -9, -10, -19, -20):
        cases.append(("err%d" % e, GC.Seq().to_run().i(sw=R.B1, pos=R.STOP0 + e)))
    for dist in (8_999, 8_000, 1_000, 999, -5, 600_000, 600_001, 150_001):
        cases.append(("dist%d" % dist, GC.Seq().to_run().i(sw=0, pos=R.STOP0 - dist)))
    for pos in (799_999, 800_000, 999_999, 1_000_000):
        s = GC.Seq().to_run().i(sw=0, btnu=1, pos=pos).i(sw=0, pos=pos).i(sw=0, btnu=1, pos=pos)
        cases.append(("horn%d" % pos, s))
    for k, words in enumerate([[], [(0x0280, 0)], [(0x0380, 0), (0x0180, 0)], [(0x1400, 0)],
                               [(R.EB, 100)], [(R.EB, 0)]]):
        s = GC.Seq().to_run().i(sw=0, pos=5000)
        for w, vel in words:
            s.i(sw=w, vel=vel, pos=5000)
        cases.append(("smooth%d" % k, s.i(sw=R.B1, pos=R.STOP0).stand(R.STOP0)))
    s = GC.Seq().i(sw=0x03DF, btnc=1).i(sw=G_POSTURE, btnc=1).i(sw=G_POSTURE).i(sw=G_POSTURE, btnc=1)
    cases.append(("calib", s))
    return cases


G_POSTURE = 0x03FE


def mode_cases():
    """Mode graph, a missing step and a double step, a reset in every mode, the overrun
    latch, standing released, the result hold."""
    s = GC.Seq().i(sw=G_POSTURE).reset()                                   # CALIB
    s.start().i(5, sw=G_POSTURE).missing().i(kind="B", sw=G_POSTURE).reset()  # DEPART
    s.to_run().i(3, sw=0, vel=100_000, pos=1000).missing().reset()        # RUN
    s.to_run().i(sw=R.B1, pos=R.STOP0 - 100).i(3, sw=R.B1, pos=R.STOP0 - 100).reset()  # APPR.
    s2 = R.judged(0)
    s.items.extend(s2.items)
    s.i(5, sw=R.B1, pos=R.STOP0).reset()                                  # SCORE
    cases = [("modes", s)]
    s = R.leg1_seq()
    s.i(sw=R.B1, pos=R.STOP1).stand(R.STOP1).i(C.SCORE_HOLD, sw=R.B1, pos=R.STOP1)
    s.i(sw=R.B1, btnc=1, pos=R.STOP1).i(sw=R.B1, pos=R.STOP1)
    s.i(C.RESULT_HOLD - 4, sw=R.B1, pos=R.STOP1)
    s.i(sw=R.B1, btnc=1, pos=R.STOP1).i(sw=R.B1, pos=R.STOP1).i(sw=R.B1, btnc=1, pos=R.STOP1)
    s.i(3, sw=G_POSTURE).reset()                                          # RESULT -> CALIB
    cases.append(("result", s))
    s = GC.Seq().to_run()
    s.i(sw=R.P5, vel=3_000_000, pos=R.STOP0 - 10_000).i(sw=0, vel=3_000_000, pos=R.STOP0 + 2_999)
    s.i(sw=0, vel=3_000_000, pos=R.STOP0 + 3_000).i(sw=0, vel=1_000_000, pos=R.STOP0 + 4_000)
    s.i(sw=0, vel=0, pos=R.STOP0 + 4_100).stand(R.STOP0 + 4_100, C.STAND_FRAMES - 1, sw=0)
    cases.append(("latch", s))
    s = GC.Seq().to_run().i(sw=R.B1, pos=R.STOP0 - 5000).i(300, sw=0, pos=R.STOP0 - 5000)
    s.i(C.STAND_FRAMES - 1, sw=R.B1, pos=R.STOP0 - 5000).i(sw=0, vel=2000, pos=R.STOP0 - 4000)
    s.i(C.STAND_FRAMES, sw=R.B1, pos=R.STOP0 - 40)
    cases.append(("released", s))
    cases.append(("leg1", R.leg1_seq()))
    return cases


def clock_cases():
    cases = [("ontime%d" % n, R.ontime_seq(n)) for n, *_ in R.ARRIVE]
    cases += [("eco%d" % k, R.eco_seq(n, vel)) for k, (n, vel, *_) in enumerate(R.ECO)]     # R155
    full = R.eco_reset_seq()                           # R157: both resets of fast_r
    leg1 = GC.Seq()
    leg1.items = full.items[:full.marks["leg1"]]
    cases += [("ecoreset_leg1", leg1), ("ecoreset", R.eco_reset_seq(1991))]
    cases.append(("timeover", GC.Seq().to_run().i(10_013, sw=0, pos=1000)))
    for t in (749, 750, 770, 771):                     # R152: the pass window's edges
        cases.append(("pass%d" % t, R._pass_after(t)[0]))    # R152: 76.0 s + 1:30.0 late
    n = -(-2340 * 4_000_000 // 663_168) - (C.STAND_FRAMES - 1)
    s = R.ontime_seq(n, e=-1500)
    cases.append(("debit", s.i(C.SCORE_HOLD, sw=R.B1, pos=R.STOP0 - 1500)))
    s = R.ontime_seq(10_000)
    cases.append(("carried", s.i(C.SCORE_HOLD, sw=R.B1, pos=R.STOP0).depart(pos=R.STOP0)))
    return cases


@pytest.mark.nvc
def test_s3_fsm_unit_cases():
    seq, where = concat(unit_cases())
    recs, max_cyc = check(seq, "s3_fsm_unit")
    for e, banner, pts in R.TIERS:                       # hand values, on the VHDL's records
        r = last(recs, where, "tier%d" % e)
        assert r[OFF + F_MODE] == Mode.M_SCORE and r[OFF + F_BANNER] == banner
    assert last(recs, where, "buffer30000")[OFF + F_MODE] == Mode.M_APPROACH
    assert last(recs, where, "buffer30000")[4] == 1                  # ats_brake: the latch
    assert last(recs, where, "buffer29999")[4] == 0
    for vel, trip in ((R.G_ATS - 1, 0), (R.G_ATS, 1)):
        assert last(recs, where, "green%d" % vel)[4] == trip
    for vel, trip in ((R.Y_OVR - 1, 0), (R.Y_OVR, 1)):
        assert last(recs, where, "zone%d" % vel)[4] == trip
    assert max_cyc <= 4096


@pytest.mark.nvc
def test_s3_fsm_modes_reset_missing_and_double_steps():
    seq, where = concat(mode_cases())
    recs, max_cyc = check(seq, "s3_fsm_modes")
    assert sum(1 for r in recs if r[0] == "M") == 2
    assert sum(1 for r in recs if r[0] == "R") >= 6 + len(where)


@pytest.mark.nvc
def test_s3_fsm_clock_cases():
    seq, where = concat(clock_cases())
    recs, max_cyc = check(seq, "s3_fsm_clock")
    for n, late, arr in R.ARRIVE:                        # R155: earliness pays nothing
        assert last(recs, where, "ontime%d" % n)[OFF + F_SCORE] == (0x012000 if late else 0x015000)
    for k, (n, vel, fast, bonus) in enumerate(R.ECO):    # R155: the steady bonus
        r = last(recs, where, "eco%d" % k)
        score = 10_000 + 2_000 + bonus
        assert r[OFF + F_SCORE] == int(str(score), 16)        # score_bcd, BCD digits
    # R157: leg 1 after a saturated leg 0 takes the whole bonus (12 000 + 15 000), and so
    # does a new game's leg 0 (15 000): fast_r cleared at the departure and at calibration
    r = last(recs, where, "ecoreset_leg1")
    assert r[OFF + F_MODE] == Mode.M_SCORE and r[OFF + F_SCORE] == 0x027000
    r = last(recs, where, "ecoreset")                    # leg 1 saturated, then a new game
    assert r[OFF + F_MODE] == Mode.M_SCORE and r[OFF + F_SCORE] == 0x015000
    for t, ok in ((749, 0), (750, 1), (770, 1), (771, 0)):          # R152, on the VHDL's records
        r = last(recs, where, "pass%d" % t)
        assert r[OFF + F_SCORE] == (0x001000 if ok else 0)
        assert r[OFF + F_BANNER] == (Banner.BN_PASS_OK if ok else Banner.BN_PASS_MISS)
    r = last(recs, where, "timeover")
    assert r[OFF + F_MODE] == Mode.M_RESULT and r[OFF + F_BANNER] == Banner.BN_TIME_OVER
    r = recs[where["timeover"][1] - 2]
    assert r[OFF + F_MODE] == Mode.M_RUN and r[OFF + F_TIME] == 0x1299


def r56_cases():
    """Ruling R56: a finished course, the arrival, the ten-second rule, the crash effect."""
    cases = [("finished", R.finished_late_seq(-1500)), ("stand_brake", R.stand_then_brake_seq()),
             ("restand", R.restand_seq()), ("last_stand", R.last_stand_seq()),
             ("still_mixed", R.still_mixed_seq())]
    cases += [("still%d" % n, R.still_seq(n)) for n in (599, 600)]
    cases += [("fx%d" % k, R.crash_seq(k)) for k in (0, 57)]
    cases += [("still_brake%d" % n, R.still_brake_seq(n)) for n in (49, 50)]
    return cases


@pytest.mark.nvc
def test_s3_fsm_r56_cases():
    seq, where = concat(r56_cases())
    recs, max_cyc = check(seq, "s3_fsm_r56")
    r = last(recs, where, "finished")                   # hand values, on the VHDL's records
    assert r[OFF + F_MODE] == Mode.M_RESULT and r[OFF + F_BANNER] == Banner.BN_SHORT
    names = [f[0] for f in FIELDS]
    assert r[OFF + F_SCORE] == 0x015000 and r[OFF + names.index("rank")] == 2
    assert last(recs, where, "stand_brake")[OFF + F_SCORE] == 0x015000      # R155: steady, not early
    assert last(recs, where, "last_stand")[OFF + F_SCORE] == 0x012000        # late: no steady bonus
    assert last(recs, where, "still599")[OFF + F_MODE] == Mode.M_APPROACH
    assert last(recs, where, "still600")[OFF + F_MODE] == Mode.M_SCORE
    assert last(recs, where, "still_brake49")[OFF + F_MODE] == Mode.M_APPROACH
    assert last(recs, where, "still_brake50")[OFF + F_MODE] == Mode.M_SCORE
    fx = names.index("fx_flash")
    assert last(recs, where, "fx0")[OFF + fx] == 0 and last(recs, where, "fx57")[OFF + fx] == 0
