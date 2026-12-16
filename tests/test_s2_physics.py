"""Stage 2 twin: train physics, km/h display and BCD (architecture §3, ruling R47).

Drafted with generative AI (Claude Opus, Stage 2 coder session).
The reference numbers were computed from the notch table before the twin
existed (Stage 2 design draft, section E) and are pinned here.
"""
import pytest

from densha import consts as C
from densha import hw
from densha import physics as P

K = C.UV_PER_KMH


def run_until(st, p, b, until, eb=0, limit=100000):
    f = 0
    while not until(st) and f < limit:
        st = P.step(st, p, b, eb_dump=eb)
        f += 1
    return st, f


def at(vel):
    return P.State(vel, 0, 0, 0)


# ------------------------------------------------------------ reference drives
def test_p1_from_rest_to_cutout():
    st, f = run_until(P.ZERO, 1, 0, lambda s: s.vel >= P.CUT_UV[1])
    assert (f, st.vel, st.pos_q >> 16) == (1646, 4529792, 56919)


def test_p6_from_rest_to_cutout():
    # R140: P6 cuts out at 120 (was 100)
    st, f = run_until(P.ZERO, 6, 0, lambda s: s.vel >= P.CUT_UV[6])
    assert (f, st.vel, st.pos_q >> 16) == (2839, 36225640, 784918)
    assert P.kmh(st.vel) == 120


def test_p6_from_rest_to_80():
    st, f = run_until(P.ZERO, 6, 0, lambda s: s.vel >= 80 * K)
    assert (f, st.vel, st.pos_q >> 16) == (1893, 24154680, 349036)


@pytest.mark.parametrize("v0,frames,mm", [(80 * K, 1085, 199567), (24154680, 1085, 199724)])
def test_b8_stop(v0, frames, mm):
    st, f = run_until(at(v0), 0, 8, lambda s: s.vel == 0)
    assert (f, st.pos_q >> 16) == (frames, mm)


def test_eb_from_80():
    st, f = run_until(at(80 * K), 0, 0, lambda s: s.vel == 0, eb=1)
    assert (f, st.pos_q >> 16) == (870, 159978)


def test_b4_from_45():
    st, f = run_until(at(45 * K), 0, 4, lambda s: s.vel == 0)
    assert (f, st.pos_q >> 16) == (1325, 137090)


def test_coast_ten_seconds_from_60():
    st = at(60 * K)
    for _ in range(603):
        st = P.step(st, 0, 0)
    assert (st.vel, 60 * K - st.vel, st.pos_q >> 16) == (17958150, 150750, 165926)
    assert st.speed_bcd == 0x059


# ------------------------------------------------------------------- the step
def test_vel_max_bound():
    assert P.VEL_MAX == 36230809 and P.VEL_MAX < (1 << P.VEL_BITS)   # R140 (R49: 30194509)
    st, top = P.ZERO, 0
    for _ in range(5000):
        st = P.step(st, 6, 0)
        top = max(top, st.vel)
    assert top == 36230800 and top <= P.VEL_MAX and P.kmh(top) == 120   # R140 (R49: 30194500)


def test_every_notch_settles_at_its_cutout():
    for p in range(1, 7):
        st, _ = run_until(P.ZERO, p, 0, lambda s: s.vel >= P.CUT_UV[p])
        for _ in range(50):
            st = P.step(st, p, 0)
            assert P.CUT_UV[p] - C.DRAG_UV <= st.vel < P.CUT_UV[p] + C.POWER_UV[p]


def test_cutout_is_strict():
    # R49: traction while vel < CUT + DRAG; at exactly that limit, none
    lim = P.CUT_UV[3] + C.DRAG_UV
    assert P.TRAC_LIM_UV[3] == lim
    st = P.step(at(lim), 3, 0)
    assert st.vel == P.CUT_UV[3]
    st = P.step(at(lim - 1), 3, 0)
    assert st.vel == lim - 1 + C.POWER_UV[3] - C.DRAG_UV
    st = P.step(at(P.CUT_UV[3]), 3, 0)
    assert st.vel == P.CUT_UV[3] + C.POWER_UV[3] - C.DRAG_UV


def test_power_and_brake_together():
    st = P.step(at(10 * K), 3, 1)
    assert st.power_cut == 1 and st.vel == 10 * K - C.DRAG_UV - C.BRAKE_UV[1]


@pytest.mark.parametrize("eb,ats", [(1, 0), (0, 1), (1, 1)])
def test_emergency_and_ats_rate_and_power_cut(eb, ats):
    st = P.step(at(10 * K), 2, 3, eb_dump=eb, ats=ats)
    assert st.vel == 10 * K - C.DRAG_UV - C.EB_UV and st.power_cut == 1
    st = P.step(at(10 * K), 0, 0, eb_dump=eb, ats=ats)
    assert st.power_cut == 0


def test_no_power_cut_without_power():
    assert P.step(at(10 * K), 0, 5).power_cut == 0
    assert P.step(at(10 * K), 4, 0).power_cut == 0


def test_drag_at_rest_and_zero_floor():
    assert P.step(P.ZERO, 0, 0) == P.ZERO
    st = P.step(at(100), 0, 8)
    assert st.vel == 0 and st.pos_q == 0
    # traction from rest is net of drag
    assert P.step(P.ZERO, 1, 0).vel == C.POWER_UV[1] - C.DRAG_UV


def test_run_en_and_pos_clr():
    s0 = P.State(5 * K, 123456789, 0, 0)
    st = P.step(s0, 6, 0, run_en=0)
    assert st.vel == 0 and st.pos_q == 123456789
    st = P.step(s0, 6, 0, run_en=0, pos_clr=1)
    assert st.vel == 0 and st.pos_q == 0
    st = P.step(s0, 6, 0, run_en=1, pos_clr=1)
    assert st.vel == 0 and st.pos_q == 0


def test_position_is_new_velocity_and_saturates():
    st = P.step(at(1000), 1, 0)
    assert st.pos_q == 1000 + C.POWER_UV[1] - C.DRAG_UV
    st = P.State(P.CUT_UV[6] - 1, P.POS_MAX - 5, 0, 0)
    st = P.step(st, 6, 0)
    assert st.pos_q == P.POS_MAX
    st = P.step(st, 6, 0)
    assert st.pos_q == P.POS_MAX


def test_position_is_exact_sum_of_velocity():
    st, total = P.ZERO, 0
    for f in range(4000):
        p, b = (6, 0) if f < 1500 else (0, 0) if f < 2500 else (0, 6)
        st = P.step(st, p, b)
        total += st.vel
    assert st.pos_q == total


def test_step_rejects_out_of_range_inputs():
    for bad in ((7, 0), (0, 9), (-1, 0)):
        with pytest.raises(hw.WidthError):
            P.step(P.ZERO, *bad)


# ---------------------------------------------------------- display and BCD
def test_display_agrees_with_thresholds():
    # ruling R22: a train exactly on k * 301815 reads k
    assert all(P.kmh(k * K) == k for k in range(128))


def test_display_whole_range():
    np = pytest.importorskip("numpy")
    # boundaries of the floor function, from exact integer arithmetic
    first = [((k << 32) + C.KMH_FROM_UV_K - 1) // C.KMH_FROM_UV_K for k in range(122)]
    bad = 0
    for k in range(121):
        if P.kmh(first[k]) != k or (first[k] and P.kmh(first[k] - 1) != k - 1):
            bad += 1
    assert bad == 0
    step = 1 << 22
    prev = 0
    worst = 0
    for lo in range(0, P.VEL_MAX + 1, step):
        v = np.arange(lo, min(lo + step, P.VEL_MAX + 1), dtype=np.int64)
        d = (v * C.KMH_FROM_UV_K) >> 32
        ref = np.searchsorted(np.array(first, dtype=np.int64), v, side="right") - 1
        worst += int((d != ref).sum())
        assert int(d[0]) >= prev and bool((np.diff(d) >= 0).all())
        prev = int(d[-1])
    assert worst == 0 and prev == 120 == P.kmh(P.VEL_MAX)


def test_bcd_exhaustive():
    bad = [n for n in range(256) if P.bcd(n, 8, 3) != int(str(n), 16)]
    assert not bad, (len(bad), bad[:3])
    bad = [n for n in range(10000) if P.bcd(n, 14, 4) != int(str(n), 16)]
    assert not bad, (len(bad), bad[:3])


def test_speed_bcd_follows_new_velocity():
    st = P.step(at(45 * K - C.POWER_UV[6] + C.DRAG_UV), 6, 0)
    assert st.vel == 45 * K and st.speed_bcd == 0x045


# ------------------------------------------------- steady readout under power (R49 F3)
@pytest.mark.parametrize("p", [1, 2, 3, 4, 5, 6])
def test_readout_steady_at_cutout(p):
    """Holding P(p) at its cut-out: once the display first reads the cut-out
    speed it never changes, and from the first frame at or above CUT(p) the
    speed never drops below it, for 2 000 frames."""
    k = C.POWER_CUTOUT_KMH[p]
    st, n = P.ZERO, 0
    while P.kmh(st.vel) != k:
        st = P.step(st, p, 0)
        n += 1
        assert n < 10000
    shown_bad = below = 0
    reached = False
    for _ in range(2000 + 50):
        st = P.step(st, p, 0)
        shown_bad += P.kmh(st.vel) != k or st.speed_bcd != P.bcd(k, 8, 3)
        reached = reached or st.vel >= P.CUT_UV[p]
        below += reached and st.vel < P.CUT_UV[p]
    assert reached and (shown_bad, below) == (0, 0), (shown_bad, below)
