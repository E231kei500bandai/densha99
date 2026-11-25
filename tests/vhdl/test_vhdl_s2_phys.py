"""Stage 2 under nvc: bin2bcd exhaustively, train_physics step by step against
the twin (the M2 Early Run), off-path cases, the step's cycle budget.

Drafted with generative AI (Claude Opus, Stage 2 coder session).
"""
import pytest

import nvc_util
from test_vhdl_s2_harness import (PKGS, assert_same, run_phys, src, strip_cycles, tb,
                                  twin_phys)

from densha import consts as C
from densha import drive as D
from densha import physics as P

K = C.UV_PER_KMH
PHYS_STEP_BUDGET = 256


def drv(p, b=0, eb=0, ats=0, run_en=1, pos_clr=0):
    return (p, b, eb, ats, run_en, pos_clr)


CLR = drv(0, pos_clr=1)


def frames_until(p, target):
    st, n = P.ZERO, 0
    while st.vel < target:
        st = P.step(st, p, 0)
        n += 1
    return n


def reference_rows():
    rows = [drv(6)] * 1893 + [drv(0, 8)] * 1085                     # A: P6 to 80, B8 stop
    rows += [CLR] + [drv(6)] * frames_until(6, 60 * K) + [drv(0)] * 603   # B: coast 10 s
    rows += [drv(3, 1)] * 5 + [drv(2, 3, eb=1)] * 5 + [drv(4, ats=1)] * 5  # C: power cut, EB, ATS
    rows += [drv(6)] * 40 + [drv(6, run_en=0)] * 3 + [drv(6)] * 5 + [drv(6, run_en=0, pos_clr=1)]
    rows += [drv(0, 8)] * 4 + [drv(0, 0, eb=1)] * 2                 # braking at rest
    for p in range(1, 7):                    # D: exact landings on CUT and on CUT + DRAG (R49)
        for target in (P.CUT_UV[p], P.TRAC_LIM_UV[p]):
            rows += [CLR] + [drv(n) for n in D.landing_drive(target)] + [drv(p)] * 3
    return rows


@pytest.mark.nvc
@pytest.mark.parametrize("bits,digits,top", [(8, 3, 255), (14, 4, 9999)])
def test_s2_bin2bcd_exhaustive(bits, digits, top):
    files = PKGS + src("bin2bcd.vhd") + tb("tb_bin2bcd.vhd")
    out, _, _ = nvc_util.simulate(files, "tb_bin2bcd", "s2_bcd{}".format(bits),
                                  generics=dict(BIN_BITS=bits, DIGITS=digits, MAX_IN=top))
    assert "TB_BIN2BCD PASS cycles={}".format(bits + 1) in out, out[-2000:]


@pytest.mark.nvc
def test_s2_phys_matches_twin():
    rows = reference_rows()
    got, worst, _ = run_phys(rows, "s2_phys_ref")
    assert_same(twin_phys(rows), strip_cycles(got), "row")
    cycles = sorted(set(r[6] for r in got))
    assert cycles == [P.STEP_CYCLES] and worst <= PHYS_STEP_BUDGET, cycles
    # the pinned reference numbers, read from the VHDL run
    v80 = got[1892]
    assert (v80[2], v80[3] >> 16) == (24154680, 349036)
    stop = got[1892 + 1085]
    assert stop[2] == 0 and got[1892 + 1084][2] > 0
    assert (stop[3] - v80[3]) >> 16 == 199724
    assert max(r[2] for r in got) <= P.VEL_MAX


@pytest.mark.nvc
def test_s2_phys_step_while_busy_is_ignored():
    rows = [drv(6)] * 30 + [drv(0, 4)] * 10 + [drv(2, 2)] * 3
    got, _, _ = run_phys(rows, "s2_phys_busy", SCENARIO="busy")
    assert_same(twin_phys(rows), strip_cycles(got), "row")


@pytest.mark.nvc
def test_s2_phys_reset_mid_step():
    rows = [drv(6)] * 60 + [drv(6, 1)] + [drv(6)] * 20
    got, _, _ = run_phys(rows, "s2_phys_rst", SCENARIO="reset", RST_ROW=60)
    assert_same(twin_phys(rows, reset_row=60), strip_cycles(got), "row")
    assert got[61][2] == C.POWER_UV[6] - C.DRAG_UV


@pytest.mark.nvc
def test_s2_phys_position_saturates():
    n = frames_until(6, P.CUT_UV[6])
    st = P.ZERO
    for _ in range(n):
        st = P.step(st, 6, 0)
    # frames at P6 until pos_q would pass 2^40 - 1, plus a margin
    total = n
    while st.pos_q < P.POS_MAX:
        st = P.step(st, 6, 0)
        total += 1
    rows = [drv(6)] * (total + 20)
    got, _, _ = run_phys(rows, "s2_phys_sat", GAP=0)
    assert_same(twin_phys(rows), strip_cycles(got), "row")
    assert got[total - 2][3] < P.POS_MAX == got[total - 1][3] == got[-1][3]


@pytest.mark.nvc
def test_s2_phys_codes_console_cannot_send():
    """R49 F2: p_notch 7 and b_notch 9..15 on a real step (the twin rejects them,
    so the expected values are worked out here by hand). p 7 applies no
    traction, b 9..15 brake at the B8 rate, power_cut still follows p /= 0."""
    drag, b3, b8, eb = 250, 7005, 22017, 27521
    up6 = 13010 - drag
    rows = [drv(6)] * 100
    vel, pos = 100 * up6, up6 * 5050                  # P6 from rest, under every cut-out
    want = []
    for row, dec, pc in [(drv(7), drag, 0), (drv(7, 3), drag + b3, 1), (drv(0, 9), drag + b8, 0),
                         (drv(0, 12), drag + b8, 0), (drv(0, 15), drag + b8, 0),
                         (drv(2, 10), drag + b8, 1), (drv(7, 15), drag + b8, 1),
                         (drv(7, eb=1), drag + eb, 1), (drv(7), drag, 0)]:
        rows.append(row)
        vel -= dec
        pos += vel
        want.append((vel, pos, pc))
    got, _, _ = run_phys(rows, "s2_phys_codes")
    assert got[99][2:4] == (100 * up6, up6 * 5050)
    assert [(r[2], r[3], r[5]) for r in got[100:]] == want
