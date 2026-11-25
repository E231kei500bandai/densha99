"""Stage 2 twin: scripted drives through console and physics together.

Drafted with generative AI (Claude Opus, Stage 2 coder session).
"""
import pytest

from densha import console as K
from densha import consts as C
from densha import drive as D
from densha import physics as P

SW = lambda *bits: sum(1 << b for b in bits)          # noqa: E731
F, N = 64, 8


def test_change_appears_in_the_next_snapshot():
    s = D.from_frames([0, SW(15), SW(15), 0, 0], F, N)
    recs = D.run(s)
    assert [r.snap.p for r in recs] == [0, 0, 1, 1, 0]


def test_both_hands_same_frame_and_straddle():
    s = D.Script(F, N, [(1 * F + 5, SW(15, 9)), (2 * F + 1, 0)], [D.CTRL_DRIVE] * 4)
    recs = D.run(s)
    assert [(r.snap.p, r.snap.b) for r in recs] == [(0, 0), (0, 0), (1, 1), (0, 0)]
    # brake settles one cycle after frame 2's tick: it lands in frame 3
    late = 2 * F - N - 2 + 1
    s = D.Script(F, N, [(1 * F + 5, SW(15)), (late, SW(15, 9))], [D.CTRL_DRIVE] * 4)
    recs = D.run(s)
    assert [(r.snap.p, r.snap.b) for r in recs] == [(0, 0), (0, 0), (1, 0), (1, 1)]
    s = D.Script(F, N, [(1 * F + 5, SW(15)), (late - 1, SW(15, 9))], [D.CTRL_DRIVE] * 4)
    assert [(r.snap.p, r.snap.b) for r in D.run(s)][2] == (1, 1)


def test_drive_matches_physics_alone():
    frames = [SW(15, 14, 13, 12, 11, 10)] * 300 + [0] * 50 + [0x03FC] * 300
    recs = D.run(D.from_frames(frames, F, N))
    st = P.ZERO
    for r in recs:
        st = P.step(st, r.snap.p, r.snap.b, eb_dump=r.snap.dump)
    assert st == recs[-1].state and recs[-1].state.vel == 0


def test_controls_reach_physics():
    ctrl = [D.CTRL_DRIVE] * 10 + [D.Ctrl(1, 0, 0, 0)] * 2 + [D.Ctrl(1, 1, 1, 0)] + \
           [D.CTRL_DRIVE] * 3 + [D.Ctrl(1, 1, 0, 1)] * 2
    s = D.Script(F, N, [(1, 0xFC00)], ctrl)
    recs = D.run(s)
    assert recs[9].state.vel > 0
    assert recs[10].state.vel == 0 and recs[11].state.pos_q == recs[9].state.pos_q
    assert recs[12].state.pos_q == 0
    assert recs[16].state.power_cut == 1


def test_blink_is_frame_bit_2():
    s = D.Script(F, N, [(1, SW(9, 7))], [D.CTRL_DRIVE] * 16)
    recs = D.run(s)
    assert [(r.led >> 8) & 1 for r in recs[1:]] == [(k >> 2) & 1 for k in range(1, 16)]


@pytest.mark.parametrize("p", [1, 2, 3, 4, 5, 6])
def test_landing_drive_hits_cutout_exactly(p):
    # landings on the traction limit CUT + DRAG (R49) and on CUT itself
    for target, after in ((P.TRAC_LIM_UV[p], P.CUT_UV[p]),
                          (P.CUT_UV[p], P.CUT_UV[p] + C.POWER_UV[p] - C.DRAG_UV)):
        st = P.ZERO
        for n in D.landing_drive(target):
            st = P.step(st, n, 0)
        assert st.vel == target
        assert P.step(st, p, 0).vel == after


def test_stimulus_round_trip(tmp_path):
    s = D.Script(F, N, [(3, SW(1, 0)), (70, SW(K.BTNC_BIT))], [D.Ctrl(1, 1, 0, 0), D.Ctrl(0, 1, 0, 1)])
    path = tmp_path / "stim.txt"
    D.write_stim(s, str(path))
    assert D.read_stim(str(path)) == s
