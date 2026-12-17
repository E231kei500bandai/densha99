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
    for idx, lim in ((0, C.LIMIT_STRAIGHT_KMH), (1, C.LIMIT_GREEN_KMH), (2, C.LIMIT_YELLOW_KMH)):
        v = C.OVERSPEED_UV[idx]
        assert v == least_vel_displaying(lim + 1)
        assert P.kmh(v) == lim + 1 and P.kmh(v - 1) == lim


def test_ats_is_the_displayed_speed_at_limit_plus_5():
    for idx, lim in ((0, C.LIMIT_STRAIGHT_KMH), (1, C.LIMIT_GREEN_KMH), (2, C.LIMIT_YELLOW_KMH)):
        v = C.ATS_UV[idx]
        assert v == least_vel_displaying(lim + 5)
        assert P.kmh(v) == lim + 5 and P.kmh(v - 1) == lim + 4


def test_hand_values_of_the_thresholds():
    # ceil((L + 1) * 2^32 / 14231): 121, 96, 46 overspeed; 125, 100, 50 ATS (R140)
    assert C.OVERSPEED_UV == (36_518_238, 28_973_148, 13_882_967)
    assert C.ATS_UV == (37_725_453, 30_180_362, 15_090_181)
    # R140: P6 settles at a display of 120, the straight's limit: no overspeed there
    assert P.kmh(P.CUT_UV[6]) == 120 and P.CUT_UV[6] < C.OVERSPEED_UV[0]
    # P5 settles at 95, the curve's limit: no overspeed on a curve
    assert P.kmh(P.TRAC_LIM_UV[5] + C.POWER_UV[5]) == 95 < 96


def test_the_yellow_signal_is_where_the_3d_world_puts_it():
    assert C.YELLOW_AT_MM == GPU.APPROACH_SIGNAL


def test_limit_bcd_matches_the_limits():
    assert G.LIMIT_BCD == tuple(P.bcd(k, 12, 3) for k in
                                (C.LIMIT_STRAIGHT_KMH, C.LIMIT_GREEN_KMH, C.LIMIT_YELLOW_KMH))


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
    # (R152's on-time pass, one a leg, was missing here before R155)
    assert len(C.PASS_AT) == len(G.STOPS)
    best = (len(G.STOPS) * (max(C.TIER_PTS) + C.ECO_PTS + C.PTS_SMOOTH + C.PTS_PASS)
            + len(C.WHISTLE) * C.PTS_HORN)
    assert best == 32_200 and G.eco_bonus(0) == C.ECO_PTS             # R155
    assert best < 10 ** 6 and best < 1 << G.SCORE_BITS
    # the accumulator meets TENTH_CYCLES exactly only at a multiple of 31 250 running
    # frames, which no game reaches (TIME OVER first): >= and > are the same machine
    run_max = len(C.LEG_TENTHS) * ((max(C.LEG_TENTHS) + C.LATE_MAX_TENTHS + 1) * 4_000_000
                                   // C.FRAME_CYCLES + C.STAND_FRAMES)
    assert run_max < 31_250


def test_the_rules_curves_are_the_sceneries():
    """R140: the limit drops to 95 exactly where the 3D track curves."""
    from densha.gpu import tables as T, consts as GPU_C
    runs, k, n = [], 0, len(T.CURVED)
    while k < n:
        if T.CURVED[k]:
            j = k
            while j < n and T.CURVED[j]:
                j += 1
            runs.append((k << GPU_C.SECTION_LOG2, j << GPU_C.SECTION_LOG2))
            k = j
        else:
            k += 1
    assert tuple(runs) == C.CURVES
