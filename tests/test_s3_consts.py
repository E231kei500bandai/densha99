"""Stage 3 constants (ruling R53): every derived number in consts.py's game block is
proved here from the numbers it derives from.

Drafted with generative AI (Claude Opus, Stage 3 coder session).
"""
from densha import consts as C
from densha import game as G
from densha import physics as P
from densha.gpu import consts as GPU


def least_vel_displaying(k):
    """The least vel whose display (vel * K) >> 32 is at least k, by bisection."""
    lo, hi = 0, 1 << 26
    while lo < hi:
        mid = (lo + hi) >> 1
        if P.kmh(mid) >= k:
            hi = mid
        else:
            lo = mid + 1
    return lo


def test_overspeed_is_the_displayed_speed_above_the_limit():
    for idx, lim in ((0, C.LIMIT_GREEN_KMH), (1, C.LIMIT_YELLOW_KMH)):
        v = C.OVERSPEED_UV[idx]
        assert v == least_vel_displaying(lim + 1)
        assert P.kmh(v) == lim + 1 and P.kmh(v - 1) == lim


def test_ats_is_the_displayed_speed_at_limit_plus_5():
    for idx, lim in ((0, C.LIMIT_GREEN_KMH), (1, C.LIMIT_YELLOW_KMH)):
        v = C.ATS_UV[idx]
        assert v == least_vel_displaying(lim + 5)
        assert P.kmh(v) == lim + 5 and P.kmh(v - 1) == lim + 4


def test_hand_values_of_the_thresholds():
    # ceil((L + 1) * 2^32 / 14231): 46 -> 13 882 967, 96 -> 28 973 148, 50, 100
    assert C.OVERSPEED_UV == (28_973_148, 13_882_967)
    assert C.ATS_UV == (30_180_362, 15_090_181)
    # P6 settles at a display of 100: it trips ATS on the green (R53, question 2)
    assert P.kmh(P.CUT_UV[6]) == 100 and P.CUT_UV[6] >= C.ATS_UV[0]
    # P5 (88) never shows overspeed on the green
    assert P.kmh(P.TRAC_LIM_UV[5] + C.POWER_UV[5]) < 96


def test_the_yellow_signal_is_where_the_3d_world_puts_it():
    assert C.YELLOW_AT_MM == GPU.APPROACH_SIGNAL


def test_limit_bcd_matches_the_limits():
    assert G.LIMIT_BCD == (P.bcd(C.LIMIT_GREEN_KMH, 8, 2), P.bcd(C.LIMIT_YELLOW_KMH, 8, 2))


def test_route_has_two_legs_far_enough_apart():
    assert G.STOPS == (2_400_000, 4_800_000)
    # leg 1 starts within the approach zone or the overrun latch's stop of leg 0:
    # its first view must be on the green and out of the brake zone
    assert G.STOPS[1] - G.STOPS[0] - 50_000 > C.YELLOW_AT_MM
    assert G.STOPS[1] - (G.STOPS[0] - C.BRAKE_ZONE_MM) < (1 << 22)   # dist fits 22 bits


def test_bounds_that_are_asserted_instead_of_clamped():
    # the pending credit drains inside M_DEPART and M_SCORE
    assert max(C.LEG_TENTHS) <= (C.DEPART_FRAMES - 1) * C.TICKS_PER_STEP
    assert max(abs(t) for t in C.TIER_TENTHS) <= (C.SCORE_HOLD - 1) * C.TICKS_PER_STEP
    # earliness is discarded at departure, so the clock never passes leg + 10 s early;
    # lateness ends the game at LATE_MAX, plus at most one debit at a station
    assert max(C.LEG_TENTHS) + max(C.TIER_TENTHS) < 5999
    assert C.LATE_MAX_TENTHS - min(C.TIER_TENTHS) < 5999
    # the most one game can score fits six digits and 20 bits
    best = len(G.STOPS) * (max(C.TIER_PTS) + C.PTS_ONTIME + C.PTS_SMOOTH) + \
        len(C.WHISTLE) * C.PTS_HORN
    assert best == 30_200 and best < 10 ** 6 and best < 1 << G.SCORE_BITS
    # the accumulator meets TENTH_CYCLES exactly only at a multiple of 31 250 running
    # frames, which no game reaches (TIME OVER first): >= and > are the same machine
    run_max = len(C.LEG_TENTHS) * ((max(C.LEG_TENTHS) + C.LATE_MAX_TENTHS + 1) * 4_000_000
                                   // C.FRAME_CYCLES + C.STAND_FRAMES)
    assert run_max < 31_250
