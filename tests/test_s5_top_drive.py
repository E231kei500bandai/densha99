"""Stage 5a twin side: tools/densha/top_drive.py (ruling R63).

Drafted with generative AI (Claude Opus, Stage 5 coder session).

The reset model, the segment twin's equality with the Stage 3 closed loop, and the
stories the scripted runs are meant to tell.
"""
import os
import re

from densha import drive as D
from densha import game_drive as GD
from densha import top_drive as T
from densha.view import Mode

HERE = os.path.dirname(os.path.abspath(__file__))
SIM = os.path.join(os.path.dirname(HERE), "tests", "vhdl", "sim_clk_wiz_0.vhd")
END = 10 ** 9


def test_lock_constant_is_the_stand_ins():
    with open(SIM) as f:
        m = re.search(r"SIM_LOCK_EDGES\s*:\s*positive\s*:=\s*(\d+)", f.read())
    assert int(m.group(1)) == T.LOCK_EDGES


def test_reset_model_power_up():
    # button released after edge 120, lock seen from cycle 99: cycle 0 after edge 123
    assert T.ok_intervals([(-1, "R", 0), (120, "R", 1)], END) == [(120, END)]
    assert T.segment_bounds([(-1, "R", 0), (120, "R", 1)], END)[0] == (123, END - 123 + 1)
    # button never pressed: the lock decides
    assert T.ok_intervals([(-1, "R", 1)], END) == [(T.LOCK_EDGES - 1, END)]


def test_reset_model_lock_never_and_drop():
    assert T.ok_intervals([(-1, "R", 1), (-1, "L", 1)], END) == []
    iv = T.ok_intervals([(-1, "R", 1), (5000, "L", 1), (5050, "L", 0)], END)
    assert iv == [(T.LOCK_EDGES - 1, 4999), (5050 + T.LOCK_EDGES, END)]


def test_reset_model_bounces():
    pins = [(-1, "R", 0), (120, "R", 1), (9000, "R", 0), (20000, "R", 1), (20100, "R", 0),
            (20300, "R", 1)]
    assert T.ok_intervals(pins, END) == [(120, 8999), (20000, 20099), (20300, END)]


def test_segment_twin_is_the_stage3_closed_loop():
    """With the frame counter of game_drive (k) the segment twin is game_drive.run()."""
    ev, recs = T.fly_words(T.StartPilot(frames=12))
    script = D.Script(T.F, T.N, [(1 if c == -1 else c, w) for c, w in ev], [D.CTRL_DRIVE] * 12)
    want = GD.run(script)
    got = T.run_segment(ev, 12)
    assert T.FCTR_OFFSET == 0
    bad = [k for k in range(12) if (got[k].out, got[k].led, got[k].snap) != (want[k].out, want[k].led,
                                                                         want[k].snap)]
    assert not bad, "frames differ: {}".format(bad)


def test_early_plan_story():
    p = T.early_plan()
    modes = [r.gst.mode for r in p.segs[0].recs]
    assert modes[:4] == [Mode.M_CALIB] * 4          # BTNC held at power-on: no start
    assert modes[4] == Mode.M_DEPART
    assert p.segs[0].recs[1].snap.btnc == 1 and p.segs[0].recs[1].snap.sw == 0xA5A5
    assert [(s.e0, s.n) for s in p.segs] == T.segment_bounds(p.pins, p.end)


def test_full_plan_story():
    p = T.full_plan()
    s0, s1 = p.segs
    bounds = T.segment_bounds(p.pins, p.end)
    assert (s0.e0, s0.n) in bounds and (s1.e0, s1.n) in bounds and len(bounds) == 4
    recs = [r for r in s0.recs if r.done + 1 < s0.n]
    assert len(recs) == len(s0.recs)                # the press comes after the last done
    modes = [r.gst.mode for r in recs]
    assert Mode.M_RUN in modes and recs[-1].gst.mode == Mode.M_RUN
    assert any(r.out.snd.horn for r in recs)
    assert any(r.snap.gap and r.out.ctl.strobe_en for r in recs)
    assert any(r.snap.dump and r.gst.mode == Mode.M_RUN for r in recs)
    assert max(r.phys.vel for r in recs) > 0
    assert all(r.gst.mode == Mode.M_CALIB for r in s1.recs)
    assert 145 < (p.end + 1) / float(T.F) < 155


def test_lock_plans():
    assert T.lock_never_plan().segs == []
    p = T.lock_drop_plan()
    assert [(s.e0, s.n) for s in p.segs] == T.segment_bounds(p.pins, p.end)
    assert p.segs[0].recs[-1].gst.mode == Mode.M_DEPART
    assert p.segs[1].recs[-1].gst.mode == Mode.M_CALIB
