"""Stage 3 twin: the rules step of game_fsm against hand-computed values
(ruling R53; architecture §6 game_fsm).

Drafted with generative AI (Claude Opus, Stage 3 coder session).

Every boundary is checked on both sides against a number worked out by hand in the
comment next to it, not against the twin itself. The same Seq cases run through
the VHDL in tests/vhdl/test_vhdl_s3_fsm.py.
"""
import pytest

from densha import consts as C
from densha import game as G
from densha import game_cases as GC
from densha.view import Mode, Banner, Aspect, Jingle

STOP0, STOP1 = 2_400_000, 4_800_000
B1, B4, EB = 0x0200, 0x03C0, 0x0001          # R138: EB fired is SW1 down, SW0 up
P5 = 0x7C00                                   # R138: SW10..14


def play(seq):
    return GC.run_states(seq)


def at(res, seq, name, off=0):
    return res[seq.marks[name] + off]


def judged(e, leg=0, sw=B1, n=C.STAND_FRAMES):
    """Arrive at stop + e (mm) on `leg` and stand n steps with a brake applied."""
    s = leg1_seq() if leg == 1 else GC.Seq().to_run()
    stop = STOP1 if leg == 1 else STOP0
    s.i(sw=sw, pos=stop + e).mark("entry")      # enters M_APPROACH
    s.stand(stop + e, n, sw=sw).mark("after")
    return s


def leg1_seq(e0=0):
    """Leg 0 stopped at e0, scored, departed: the next item runs leg 1."""
    s = GC.Seq().to_run()
    s.i(sw=B1, pos=STOP0 + e0).stand(STOP0 + e0).mark("score0")
    s.i(C.SCORE_HOLD - 1, sw=B1, pos=STOP0 + e0).i(sw=B1, pos=STOP0 + e0).mark("depart1")
    s.depart(pos=STOP0 + e0)
    return s


PASS_STEPS = 1 + C.PASS_BANNER_FRAMES


def past_pass(s, leg=0):
    """R152: the pass out of the way. One step at the pass point (judged off schedule:
    far early), then PASS_BANNER_FRAMES more there: the banner has gone and the rest of
    the leg, LEG_TENTHS - PASS_TENTHS = 710 tenths at 16 a step (45 steps), is credited.
    These PASS_STEPS are running steps like any other, so a count of running steps that
    includes them keeps its clock arithmetic: the leg's credit is LEG_TENTHS as before
    R152, and the pass adds no points. test_past_pass_leaves_the_leg_as_before_r152
    checks this."""
    p = C.PASS_AT[leg]
    return s.i(sw=0, pos=p).i(C.PASS_BANNER_FRAMES, sw=0, pos=p).mark("passed")


# ------------------------------------------------------------------- modes
def test_reference_constants():
    assert G.STOPS == (STOP0, STOP1) and G.LAST_LEG == 1
    assert G.LATE_MAX_BCD == 0x1300
    assert G.tenths_bcd(1470) == 0x2270 and G.tenths_bcd(5999) == 0x9599


def test_calibration_start_needs_posture_and_a_new_press():
    s = GC.Seq()
    s.i(sw=0x03DF, btnc=1)                       # wrong posture, pressed
    s.i(sw=G.POSTURE, btnc=1)                    # posture fixed, still held: no new press
    s.i(sw=G.POSTURE)                            # released
    s.i(sw=G.POSTURE, btnc=1)                    # pressed: start
    r = play(s)
    assert [x[0].mode for x in r] == [Mode.M_CALIB] * 3 + [Mode.M_DEPART]
    assert r[3][1].snd.jingle == Jingle.J_DEPART and r[3][1].snd.jingle_go == 1


def test_button_held_through_reset_does_not_start():
    s = GC.Seq().i(sw=G.POSTURE, btnc=1).i(sw=G.POSTURE).i(sw=G.POSTURE, btnc=1)
    assert [x[0].mode for x in play(s)] == [Mode.M_CALIB, Mode.M_CALIB, Mode.M_DEPART]


def test_calibration_view_and_controls():
    r = play(GC.Seq().i(sw=0x03DD).i(sw=G.POSTURE))       # SW5 down, EB fired (R138)
    o0, o1 = r[0][1], r[1][1]
    assert o0.ctl == (0, 1, 0, 0)                 # run_en, pos_clr, ats, strobe
    assert o0.view.gap_mask == 0 and o0.view.b_notch == 7 and o0.view.eb_dump == 1
    assert o0.view.banner == Banner.BN_NONE and o1.view.banner == Banner.BN_CONTROLLER_READY
    # the brake bank becomes correct in item 1: one confirmation chirp; the throttle
    # bank was already correct in item 0 (reset ok_prev = 0): chirp there too
    assert (o0.snd.ok_chirp, o1.snd.ok_chirp) == (1, 1)


def test_departure_is_120_frames_and_the_shutter_opens():
    s = GC.Seq().to_run()
    r = play(s)
    d0 = s.marks["depart"] - 1                    # the press item enters M_DEPART
    modes = [x[0].mode for x in r[d0:d0 + 121]]
    assert modes == [Mode.M_DEPART] * 120 + [Mode.M_RUN]
    wipes = [x[1].view.wipe for x in r[d0:d0 + 62]]
    assert wipes[:3] == [0, 10, 20] and wipes[60] == 600 and wipes[61] == 600
    assert r[d0][1].ctl == (0, 0, 0, 1) and r[d0 + 120][1].ctl == (1, 0, 0, 1)
    # the time to the pass, 76.0 s (R152), was credited 16 a frame during M_DEPART
    assert r[d0 + 120][1].view.time_bcd == 0x1160 and r[d0 + 120][0].pend == 0


def test_btnc_means_nothing_while_driving_and_scoring():
    s = GC.Seq().to_run()
    s.i(sw=0, btnc=1, pos=1000).i(sw=0, pos=1000)                        # M_RUN
    s.i(sw=B1, pos=STOP0 - 100).i(sw=B1, btnc=1, pos=STOP0 - 100)          # M_APPROACH
    s.i(sw=B1, pos=STOP0 - 100).mark("stand")
    s.stand(STOP0 - 100, C.STAND_FRAMES - 2).mark("score")
    s.i(sw=B1, btnc=1, pos=STOP0 - 100).i(sw=B1, pos=STOP0 - 100)          # M_SCORE
    r = play(s)
    run = s.marks["run"]
    assert r[run][0].mode == Mode.M_RUN and r[run + 2][0].mode == Mode.M_APPROACH
    assert r[run + 3][0].stand == 1                # the press did not stop the count
    sc = s.marks["score"]
    assert r[sc - 1][0].mode == Mode.M_SCORE and r[sc + 1][0].mode == Mode.M_SCORE
    assert r[sc + 1][0].score == r[sc - 1][0].score


def test_score_departs_by_itself_after_180_frames():
    s = leg1_seq()
    r = play(s)
    sc = s.marks["score0"] - 1                    # the judging item
    assert r[sc][0].mode == Mode.M_SCORE and r[sc - 1][0].mode == Mode.M_APPROACH
    modes = [x[0].mode for x in r[sc:sc + 181]]
    assert modes == [Mode.M_SCORE] * 180 + [Mode.M_DEPART]
    assert r[sc + 180][0].leg == 1 and r[sc + 179][0].leg == 0
    assert r[s.marks["run"] - 1][0].mode == Mode.M_RUN


def test_result_ignores_btnc_for_its_hold_then_returns_to_calibration():
    s = leg1_seq()
    s.i(sw=B1, pos=STOP1).stand(STOP1).mark("score1")
    s.i(C.SCORE_HOLD, sw=B1, pos=STOP1).mark("result")      # the last enters M_RESULT
    s.i(sw=B1, btnc=1, pos=STOP1).i(sw=B1, pos=STOP1)        # pressed at mtimer 0: ignored
    s.i(C.RESULT_HOLD - 4, sw=B1, pos=STOP1).mark("held")    # old mtimers 2..177
    s.i(sw=B1, btnc=1, pos=STOP1).i(sw=B1, pos=STOP1)        # old 178: ignored, release
    s.i(sw=B1, btnc=1, pos=STOP1).mark("calib")              # old 180 >= 179: CALIB
    r = play(s)
    res = s.marks["result"] - 1
    assert r[res][0].mode == Mode.M_RESULT and r[res - 1][0].mode == Mode.M_SCORE
    assert all(x[0].mode == Mode.M_RESULT for x in r[res:s.marks["calib"] - 1])
    assert r[s.marks["calib"] - 1][0].mode == Mode.M_CALIB
    assert r[s.marks["calib"] - 1][1].ctl == (0, 1, 0, 0)


def test_a_missing_or_reset_step_in_every_mode():
    s = GC.Seq().to_run().reset()
    r = play(s)
    assert r[-1][0] == G.RESET


# ------------------------------------------------------------------- tiers
TIERS = [  # e mm, tier banner, tier points (hand: R146 and R145 in mm, R53 change 1)
    (-301, Banner.BN_SHORT, 0), (-300, Banner.BN_GREAT, 5000),
    (-10, Banner.BN_GREAT, 5000), (-9, Banner.BN_PERFECT, 10000),
    (9, Banner.BN_PERFECT, 10000), (10, Banner.BN_GREAT, 5000),
    (300, Banner.BN_GREAT, 5000), (301, Banner.BN_LATE, 2000),
    (2000, Banner.BN_LATE, 2000), (2001, Banner.BN_OVERRUN, 0),
    (29_999, Banner.BN_OVERRUN, 0), (30_000, Banner.BN_OVERRUN, 0),
]


@pytest.mark.parametrize("e,banner,pts", TIERS)
def test_tier_boundaries_leg0(e, banner, pts):
    s = judged(e)
    r = play(s)
    st, out = r[-1]
    assert st.mode == Mode.M_SCORE and out.view.banner == banner
    # never at ECO_UV: the whole steady bonus +3000 (R155); clean: +2000
    ok = banner in (Banner.BN_PERFECT, Banner.BN_GREAT, Banner.BN_LATE)
    assert st.score == pts + (2000 + 3000 if ok else 0)
    assert r[-2][0].mode == Mode.M_APPROACH       # 59 standing steps were not enough


@pytest.mark.parametrize("e,latch", [(29_999, 0), (30_000, 1)])
def test_no_buffer_at_the_last_station(e, latch):
    # R145: the last station is overrun as the first; the latch at the platform's end
    s = leg1_seq()
    s.i(sw=0, vel=5000, pos=STOP1 + e).i(sw=0, vel=5000, pos=STOP1 + e).mark("crash")
    st, out = play(s)[-1]
    assert st.mode == Mode.M_APPROACH and st.crash == 0 and out.view.fx_flash == 0
    assert (st.ovl, out.ctl.ats_brake) == (latch, latch)


def test_through_station_overrun_latches_the_ats_brake_without_penalty():
    s = GC.Seq().to_run()
    s.i(sw=P5, vel=3_000_000, pos=STOP0 - 10_000)      # M_APPROACH entry (40 km/h is 12 M UV)
    s.i(sw=0, vel=3_000_000, pos=STOP0 + 29_999)       # not yet (R145: the platform's end)
    s.i(sw=0, vel=3_000_000, pos=STOP0 + 30_000).mark("latch")
    s.i(sw=0, vel=1_000_000, pos=STOP0 + 31_000)
    s.i(sw=0, vel=0, pos=STOP0 + 31_100).mark("stood")  # no notch: the latch is the brake
    s.stand(STOP0 + 31_100, C.STAND_FRAMES - 1, sw=0).mark("score")
    r = play(s)
    la = s.marks["latch"]
    assert r[la - 2][1].ctl.ats_brake == 0 and r[la - 1][1].ctl.ats_brake == 1
    assert r[la - 1][1].view.banner == Banner.BN_ATS and r[la - 1][0].score == 0
    assert r[la - 1][0].clean == 0 and r[la - 1][0].ats == 0
    assert r[s.marks["score"] - 2][0].mode == Mode.M_APPROACH
    st, out = r[s.marks["score"] - 1]
    assert st.mode == Mode.M_SCORE and out.view.banner == Banner.BN_OVERRUN and st.score == 0
    assert out.ctl.ats_brake == 0 and st.ovl == 0


def test_standing_with_the_brakes_released_is_never_judged():
    s = GC.Seq().to_run()
    s.i(sw=B1, pos=STOP0 - 5000)                        # M_APPROACH entry
    s.i(300, sw=0, pos=STOP0 - 5000)                    # stood, brakes released
    s.i(C.STAND_FRAMES - 1, sw=B1, pos=STOP0 - 5000).mark("59")
    s.i(sw=0, vel=2000, pos=STOP0 - 4000)               # creeps: counter cleared
    s.i(C.STAND_FRAMES, sw=B1, pos=STOP0 - 40).mark("judged")
    r = play(s)
    assert all(x[0].mode == Mode.M_APPROACH for x in r[:s.marks["judged"] - 1][-361:])
    assert r[s.marks["59"] - 1][0].stand == 59
    st, out = r[s.marks["judged"] - 1]
    assert st.mode == Mode.M_SCORE and out.view.banner == Banner.BN_GREAT     # 4 cm: R146
    assert out.view.err_bcd == 0x004 and out.view.dock == 1


def test_the_emergency_brake_counts_as_a_brake():
    st = play(judged(0, sw=EB))[-1][0]
    assert st.mode == Mode.M_SCORE and st.tier == G.PERFECT


# ------------------------------------------------------------------ readouts
@pytest.mark.parametrize("e,err_bcd,dock,over", [
    (-40, 0x004, 1, 0), (300, 0x030, 1, 1), (309, 0x030, 1, 1), (310, 0x031, 1, 1),
    (-2000, 0x200, 1, 0), (2000, 0x200, 1, 1), (-2001, 0x999, 0, 0), (-8000, 0x999, 0, 0),
    (0, 0x000, 1, 0), (1, 0x000, 1, 1), (-9, 0x000, 1, 0), (9, 0x000, 1, 1),
    (-10, 0x001, 1, 0), (-19, 0x001, 1, 0), (-20, 0x002, 1, 0)])
def test_err_cm_is_the_floor_and_saturates_off_the_dock(e, err_bcd, dock, over):
    # R146: rounded down, so the TV reads 0 cm exactly on a PERFECT (|e| <= 9 mm)
    s = GC.Seq().to_run().i(sw=B1, pos=STOP0 + e)       # enters M_APPROACH
    v = play(s)[-1][1].view
    assert (v.err_bcd, v.dock, v.err_over) == (err_bcd, dock, over)


# R152: before the pass the readout counts to the pass point; 1 039 999 mm is the farthest
# from the stop past it (the pass is judged on this step, so the readout is to the stop)
@pytest.mark.parametrize("dist,bcd", [(1_039_999, 0x1039), (8_999, 0x0008), (8_000, 0x0008),
                                      (1_000, 0x0001), (999, 0x0000), (0, 0), (-5, 0)])
def test_metres_to_go_is_the_floor(dist, bcd):
    s = GC.Seq().to_run().i(sw=0, pos=STOP0 - dist)
    assert play(s)[-1][1].view.dist_bcd == bcd


def test_cruising_readouts_are_zero_off_the_approach():
    v = play(GC.Seq().to_run().i(sw=P5, pos=100_000, vel=85 * C.UV_PER_KMH))[-1][1].view
    # R152: before the pass the distance is to the pass point: 1 360 000 - 100 000 mm
    assert (v.err_bcd, v.dock, v.err_over, v.dist_bcd) == (0, 0, 0, 0x1260)
    assert v.speed_bcd == 0x085 and v.limit_bcd == 0x120 and v.aspect == Aspect.A_GREEN


# R140: curve 1 runs 1 769 472 .. 1 900 544 mm; its warning starts 300 m before it.
# STOP0 - 600 000 = 1 800 000 is on it: the caution and the curve overlap there.
@pytest.mark.parametrize("pos,aspect,limit", [
    (1_469_471, Aspect.A_GREEN, 0x120), (1_469_472, Aspect.A_CURVE, 0x120),
    (1_769_471, Aspect.A_CURVE, 0x120), (1_769_472, Aspect.A_CURVE, 0x95),
    (1_799_999, Aspect.A_CURVE, 0x95), (1_800_000, Aspect.A_YELLOW, 0x95),
    (1_900_543, Aspect.A_YELLOW, 0x95), (1_900_544, Aspect.A_YELLOW, 0x120)])
def test_curves_and_the_yellow_signal(pos, aspect, limit):
    v = play(past_pass(GC.Seq().to_run()).i(sw=0, pos=pos))[-1][1].view      # R152
    assert (v.aspect, v.limit_bcd, v.mode) == (aspect, limit, Mode.M_RUN)
    assert v.banner == (Banner.BN_STATION_AHEAD if aspect == Aspect.A_YELLOW else Banner.BN_NONE)


def test_the_limit_is_45_only_in_the_brake_zone():
    v = play(GC.Seq().to_run().i(sw=B1, pos=STOP0 - 150_000))[-1][1].view
    assert (v.mode, v.limit_bcd, v.aspect) == (Mode.M_APPROACH, 0x45, Aspect.A_YELLOW)


def test_the_signal_is_red_while_standing():
    # R142: red through the departure, the score and the result
    s = leg1_seq()
    r = play(s)
    assert r[s.marks["depart"] - 1][1].view.aspect == Aspect.A_RED
    assert r[s.marks["score0"] - 1][1].view.aspect == Aspect.A_RED
    assert r[s.marks["run"] - 1][1].view.aspect == Aspect.A_GREEN


@pytest.mark.parametrize("dist,mode", [(150_001, Mode.M_RUN), (150_000, Mode.M_APPROACH)])
def test_the_brake_zone(dist, mode):
    st, out = play(past_pass(GC.Seq().to_run()).i(sw=0, pos=STOP0 - dist))[-1]     # R152
    assert st.mode == mode
    assert out.view.banner == (Banner.BN_BRAKE_ZONE if mode == Mode.M_APPROACH
                               else Banner.BN_STATION_AHEAD)


# ----------------------------------------------------------- clock
def test_the_clock_ticks_on_the_phase_accumulator():
    s = GC.Seq().to_run().i(6, sw=0, pos=1000).mark("t6").i(sw=0, pos=1000).mark("t7")
    r = play(s)
    # 6 x 663 168 = 3 979 008 < 4 000 000: no tick; 7 x = 4 642 176: one tick
    assert r[s.marks["t6"] - 1][1].view.time_bcd == 0x1160
    assert r[s.marks["t7"] - 1][1].view.time_bcd == 0x1159
    assert r[s.marks["t7"] - 1][0].acc == 642_176


def ontime_seq(n_run, e=0):
    """n_run running steps up to and including the first standing step: the arrival
    snapshot is 1470 - floor(n_run * 663168 / 4e6) tenths (negative: late). The first
    PASS_STEPS of them take the pass (R152): 760 + 710 = 1470 credited."""
    s = past_pass(GC.Seq().to_run())
    s.i(n_run - 2 - PASS_STEPS, sw=0, pos=C.PASS_AT[0])
    s.i(sw=B1, pos=STOP0 + e).mark("snap")       # M_APPROACH entry, then the snapshot
    s.stand(STOP0 + e)
    return s


ARRIVE = [  # n_run, late, arr: the arrival snapshot (R155: no longer paid for)
    (7057, 0, 0x0301),   # floor(7057 x 0.165792) = 1169: 30.1 s early
    (7058, 0, 0x0300),   # 1170: 30.0 s
    (7064, 0, 0x0299),   # 1171: 29.9 s
    (8807, 0, 0x0010),   # 1460: 1.0 s
    (8813, 0, 0x0009),   # 1461: 0.9 s
    (8873, 1, 0x0001),   # 1471: 0.1 s late
]


@pytest.mark.parametrize("n_run,late,arr", ARRIVE)
def test_arrival_snapshot_and_earliness_pays_nothing(n_run, late, arr):
    """R155 replaced R143's early bonus: earliness pays nothing; a train that never ran
    fast (vel 0 throughout) takes the whole steady bonus, 3 000, if it is not late."""
    s = ontime_seq(n_run)
    r = play(s)
    st = r[-1][0]
    assert st.mode == Mode.M_SCORE and st.arr == arr and st.fast == 0
    assert r[s.marks["snap"]][0].late == late            # the clock's side at the snapshot
    assert st.score == 10_000 + 2_000 + (0 if late else 3_000)


def eco_seq(n_fast, vel=C.ECO_UV, e=0, n_run=2200):
    """R155: the pass, then n_fast running steps at `vel` on the straight (green limit
    121, so no overspeed), then standing still until running step n_run, which arrives
    at STOP0 + e. Running steps PASS_STEPS + 1 .. PASS_STEPS + n_fast = 122 .. 121 + n
    hold floor((121 + n) x 0.165792) - floor(121 x 0.165792) = floor((121 + n) x
    0.165792) - 20 clock ticks."""
    s = past_pass(GC.Seq().to_run())
    s.i(n_fast, sw=0, vel=vel, pos=C.PASS_AT[0]).mark("fast")
    s.i(n_run - 2 - PASS_STEPS - n_fast, sw=0, pos=C.PASS_AT[0])
    s.i(sw=B1, pos=STOP0 + e).mark("snap")
    s.stand(STOP0 + e)
    return s


ECO = [  # n_fast, vel, fast, bonus (R155: 3 000 less 10 a tenth at ECO_UV or more, at most 300)
    (1991, C.ECO_UV - 1, 0, 3000),   # displayed 100 km/h: never counts
    (5, C.ECO_UV, 0, 3000),          # 126 x 0.165792 = 20.89: no tick in them
    (6, C.ECO_UV, 1, 2990),          # 127 x = 21.06: one
    (1804, C.ECO_UV, 299, 10),       # 1925 x = 319.15
    (1809, C.ECO_UV, 299, 10),       # 1930 x = 319.98
    (1810, C.ECO_UV, 300, 0),        # 1931 x = 320.14
    (1991, C.ECO_UV, 300, 0),        # 2112 x = 350.15: 330 tenths, saturated at 300
]


@pytest.mark.parametrize("fast,bonus", [(0, 3000), (1, 2990), (2, 2980), (150, 1500), (299, 10), (300, 0)])
def test_eco_bonus(fast, bonus):
    assert G.eco_bonus(fast) == bonus


def test_eco_threshold_is_the_least_velocity_shown_above_100():
    assert C.ECO_MAX_TENTHS * 10 == C.ECO_PTS
    assert ((C.ECO_UV * C.KMH_FROM_UV_K) >> 32) == 101
    assert (((C.ECO_UV - 1) * C.KMH_FROM_UV_K) >> 32) == 100


@pytest.mark.parametrize("n_fast,vel,fast,bonus", ECO)
def test_steady_bonus(n_fast, vel, fast, bonus):
    s = eco_seq(n_fast, vel)
    r = play(s)
    assert r[s.marks["fast"] - 1][0].fast == fast
    assert r[s.marks["snap"] - 1][0].fast == fast        # nothing counted standing
    st = r[-1][0]
    assert st.mode == Mode.M_SCORE and st.tier == G.PERFECT and st.clean == 1
    assert st.fast == fast and st.score == 10_000 + 2_000 + bonus


def test_steady_counts_in_the_brake_zone():
    """M_APPROACH is running: 12 steps at ECO_UV 100 m from the stop are 2 tenths
    (running steps 2 .. 13: floor(13 x 0.165792) - floor(1 x 0.165792) = 2)."""
    s = GC.Seq().to_run().i(sw=0, pos=STOP0 - 100_000).mark("in")
    s.i(12, sw=0, vel=C.ECO_UV, pos=STOP0 - 100_000).mark("out")
    r = play(s)
    assert r[s.marks["in"] - 1][0].mode == Mode.M_APPROACH and r[s.marks["in"] - 1][0].fast == 0
    assert r[s.marks["out"] - 1][0].mode == Mode.M_APPROACH and r[s.marks["out"] - 1][0].fast == 2


def test_steady_bonus_needs_a_good_stop():
    st = play(ontime_seq(8686, e=-1500))[-1][0]
    assert st.tier == G.SHORT and st.fast == 0 and st.score == 0
    st = play(eco_seq(6, e=-1500))[-1][0]
    assert st.tier == G.SHORT and st.fast == 1 and st.score == 0
    st = play(eco_seq(6, e=1500))[-1][0]                 # 1.5 m long: LATE pays it
    assert st.tier == G.LATE and st.score == 2_000 + 2_990 + 2_000


def test_steady_holds_out_of_running_and_resets_at_leg_one():
    """Leg 0 runs 1 tenth fast and stops PERFECT; the score hold and M_DEPART at ECO_UV
    count nothing (no clock); the departure to leg 1 clears it."""
    s = eco_seq(6)
    s.i(C.SCORE_HOLD - 1, sw=B1, vel=C.ECO_UV, pos=STOP0).mark("held")
    s.i(sw=B1, vel=C.ECO_UV, pos=STOP0).mark("depart1")
    s.i(C.DEPART_FRAMES - 1, sw=G.POSTURE, vel=C.ECO_UV, pos=STOP0).mark("run1")
    r = play(s)
    h = r[s.marks["held"] - 1][0]
    assert h.mode == Mode.M_SCORE and h.fast == 1
    d = r[s.marks["depart1"] - 1][0]
    assert d.mode == Mode.M_DEPART and d.leg == 1 and d.fast == 0
    assert r[s.marks["run1"] - 1][0].mode == Mode.M_DEPART and r[s.marks["run1"] - 1][0].fast == 0


def eco_reset_seq(leg1_fast=0):
    """R155 review (R157): both resets of `fast` seen in the score. Leg 0 runs saturated
    (eco_seq(1810): fast 300, bonus 0) and stops PERFECT: 12 000. Leg 1 passes far early
    and stops PERFECT with nothing fast: + 10 000 + 2 000 + 3 000 = 27 000 only if the
    departure cleared fast (300 kept would pay 0: 24 000). The game ends; BTNC leaves the
    result, a new game starts from calibration and leg 0 stops PERFECT with nothing fast:
    15 000 only if the calibration start cleared fast. With leg1_fast = 1991 leg 1 runs
    at ECO_UV too (330 or more tenths whatever the tick phase: saturated, + 12 000, and
    fast is 300 at the result), so the calibration start has something to clear."""
    s = eco_seq(1810)
    s.i(C.SCORE_HOLD - 1, sw=B1, pos=STOP0).i(sw=B1, pos=STOP0).depart(pos=STOP0)
    past_pass(s, leg=1)
    if leg1_fast:
        s.i(leg1_fast, sw=0, vel=C.ECO_UV, pos=C.PASS_AT[1])
    s.i(sw=B1, pos=STOP1).stand(STOP1).mark("leg1")
    s.i(C.SCORE_HOLD, sw=B1, pos=STOP1).i(C.RESULT_HOLD, sw=B1, pos=STOP1).mark("result")
    s.i(sw=B1, btnc=1, pos=STOP1).i(sw=G.POSTURE)
    s.to_run()
    past_pass(s)
    s.i(sw=B1, pos=STOP0).stand(STOP0).mark("again")
    return s


def test_steady_resets_seen_in_the_score():
    s = eco_reset_seq()
    r = play(s)
    l1 = r[s.marks["leg1"] - 1][0]
    assert l1.mode == Mode.M_SCORE and l1.leg == 1 and l1.tier == G.PERFECT
    assert l1.fast == 0 and l1.score == 12_000 + 15_000
    assert r[s.marks["result"] - 1][0].mode == Mode.M_RESULT
    g = r[s.marks["again"] - 1][0]
    assert g.mode == Mode.M_SCORE and g.leg == 0 and g.fast == 0 and g.score == 15_000
    s = eco_reset_seq(1991)
    r = play(s)
    l1 = r[s.marks["leg1"] - 1][0]
    assert l1.tier == G.PERFECT and l1.fast == 300 and l1.score == 12_000 + 12_000
    assert r[s.marks["result"] - 1][0].fast == 300
    g = r[s.marks["again"] - 1][0]
    assert g.mode == Mode.M_SCORE and g.leg == 0 and g.fast == 0 and g.score == 15_000


def test_steady_resets_at_calibration_start():
    st = G.RESET._replace(fast=123)
    st2, _ = G.step(st, GC.inp(sw=G.POSTURE))
    assert st2.mode == Mode.M_CALIB and st2.fast == 123                # no press: kept
    st3, _ = G.step(st2, GC.inp(sw=G.POSTURE, btnc=1))
    assert st3.mode == Mode.M_DEPART and st3.fast == 0


def test_time_over_at_ninety_seconds_late():
    # 1470 + 900 = 2370 ticks: first at running step ceil(2370 x 4e6 / 663168) = 14 296;
    # the 14 295th has floor(14295 x 0.165792) = 2369 (1:29.9 late)
    # R152: the first PASS_STEPS of them take the pass, so 1470 is credited as before
    s = past_pass(GC.Seq().to_run()).i(14_295 - PASS_STEPS, sw=0, pos=C.PASS_AT[0]).mark("899")
    s.i(sw=0, pos=C.PASS_AT[0]).mark("900")
    r = play(s)
    a, b = r[s.marks["899"] - 1], r[s.marks["900"] - 1]
    assert a[0].mode == Mode.M_RUN and (a[0].late, a[0].clk) == (1, 0x1299)
    assert b[0].mode == Mode.M_RESULT and b[1].view.banner == Banner.BN_TIME_OVER
    assert b[1].view.rank == 4 and b[1].view.time_late == 1 and b[1].view.time_bcd == 0x1300


def test_tier_seconds_then_early_discarded_at_departure():
    s = leg1_seq()                                 # leg 0 PERFECT, early by about 2:25
    r = play(s)
    sc = s.marks["score0"] - 1
    before = r[sc][0].clk
    after = r[sc + 179][0].clk                     # +10.0 s credited 16 a frame
    # 61 running steps to the judging step: floor(61 x 0.165792) = 10 ticks
    assert r[sc][0].late == 0 and before == 0x2260
    assert after == 0x2360
    assert r[s.marks["run"] - 1][1].view.time_bcd == 0x1160       # earliness gone; the time to the pass (R152)


def test_lateness_is_carried():
    s = ontime_seq(10_000)                         # floor(10000 x 0.165792) = 1657: late 18.7
    s.i(C.SCORE_HOLD, sw=B1, pos=STOP0).depart(pos=STOP0)
    r = play(s)
    # 60 standing steps, the snapshot is the first: 10 059 running steps, 1667 ticks,
    # late 19.7; +10.0 s: late 9.7; then the time to the pass, 76.0 s, credited (R152):
    # 1:06.3 early
    sc = [x[0].mode for x in r].index(Mode.M_SCORE)
    assert (r[sc][0].late, r[sc][0].clk) == (1, 0x0197)
    assert r[-1][1].view.time_bcd == 0x1063 and r[-1][1].view.time_late == 0


def test_a_debit_at_the_station_can_end_the_game():
    # SHORT stop (-5.0 s) at 1:27.0 late: 1:32.0 after the debit: TIME OVER at the hold's end
    # 1470 + 870 = 2340 ticks at the judging step: first n = ceil(2340 x 4e6 / 663168)
    n = -(-2340 * 4_000_000 // 663_168) - (C.STAND_FRAMES - 1)
    s = ontime_seq(n, e=-1500)
    s.i(C.SCORE_HOLD, sw=B1, pos=STOP0 - 1500)
    r = play(s)
    sc = [x[0].mode for x in r].index(Mode.M_SCORE)
    assert (r[sc][0].late, r[sc][0].clk) == (1, 0x1270) and r[sc][0].tier == G.SHORT
    assert r[-1][0].mode == Mode.M_RESULT and r[-1][1].view.banner == Banner.BN_TIME_OVER


def finished_late_seq(e1):
    """Leg 0 PERFECT and clean, far early (15 000); leg 1 judged at STOP1 + e1 (mm) with
    the clock at 1:27.0 late. Leg 0 ran 61 steps: 10 ticks, acc 453 248 carried. Leg 1:
    the first k with 453 248 + k x 663 168 >= 2 340 x 4e6 is 14 114 (1470 + 870 = 2340
    ticks); k - 59 running steps to the first standing step, the first PASS_STEPS of
    them taking leg 1's pass (R152: 760 + 710 credited, as 1470 before)."""
    s = past_pass(leg1_seq(), leg=1)
    s.i(14_114 - 59 - 2 - PASS_STEPS, sw=0, pos=C.PASS_AT[1])
    s.i(sw=B1, pos=STOP1 + e1).stand(STOP1 + e1).mark("judged")
    s.i(C.SCORE_HOLD, sw=B1, pos=STOP1 + e1).mark("end")
    return s


def test_a_finished_course_is_never_time_over():
    # SHORT (-1.5 m): 0 points, -5.0 s: 1:32.0 late at the hold's end; the course is done
    s = finished_late_seq(-1500)
    r = play(s)
    j = s.marks["judged"] - 1
    assert r[j][0].mode == Mode.M_SCORE and r[j][0].tier == G.SHORT
    assert (r[j][0].late, r[j][0].clk) == (1, 0x1270) and r[j - 1][0].mode == Mode.M_APPROACH
    st, out = r[-1]
    assert (st.late, st.clk) == (1, 0x1320)
    assert st.mode == Mode.M_RESULT and r[-2][0].mode == Mode.M_SCORE
    assert out.view.banner == Banner.BN_SHORT and st.tover == 0
    assert st.score == 15_000 and out.view.rank == 2          # 13 000 <= 15 000 < 21 000 (R155)


def stand_then_brake_seq():
    """Rolls to a stand with no brake at running step 8686 (1440: 3.0 s early),
    applies B1 300 steps later (8986: floor(8986 x 0.165792) = 1489, 1.9 s late).
    Not 20 s later: standing 600 steps would be judged by the ten-second rule.
    The first PASS_STEPS running steps take the pass (R152)."""
    s = past_pass(GC.Seq().to_run())
    s.i(8686 - 3 - PASS_STEPS, sw=0, pos=C.PASS_AT[0])
    s.i(sw=0, vel=1000, pos=STOP0 - 30)                  # M_APPROACH entry, rolling
    s.i(sw=0, vel=1000, pos=STOP0 - 10)
    s.i(sw=0, vel=0, pos=STOP0).mark("stood")            # comes to a stand: the arrival
    s.i(299, sw=0, pos=STOP0)
    s.i(sw=B1, pos=STOP0).mark("brake")
    s.stand(STOP0, C.STAND_FRAMES - 1)
    return s


def test_arrival_is_when_the_train_stands_not_when_the_brake_goes_on():
    s = stand_then_brake_seq()
    r = play(s)
    assert r[s.marks["stood"] - 1][0].arr == 0x0030 and r[s.marks["stood"] - 1][0].late == 0
    assert r[s.marks["brake"] - 1][0].clk == 0x0019 and r[s.marks["brake"] - 1][0].late == 1
    st = r[-1][0]
    assert st.mode == Mode.M_SCORE and r[-2][0].mode == Mode.M_APPROACH
    # R155: the steady bonus, not the earliness, is paid: vel never reaches ECO_UV
    assert st.arr == 0x0030 and st.fast == 0 and st.score == 10_000 + 3_000 + 2_000


def restand_seq():
    """Stands with B1 at 5 m short at step 8686 (3.0 s early), holds 30 steps, creeps 2, and
    stands again at the line at step 8718 (floor(8718 x 0.165792) = 1445: 2.5 s early).
    The first PASS_STEPS running steps take the pass (R152)."""
    s = past_pass(GC.Seq().to_run())
    s.i(8686 - 2 - PASS_STEPS, sw=0, pos=C.PASS_AT[0])
    s.i(sw=B1, vel=1000, pos=STOP0 - 5000)               # entry, braking
    s.i(sw=B1, pos=STOP0 - 5000).mark("first")           # first stand: 0x0020 early
    s.i(29, sw=B1, pos=STOP0 - 5000)
    s.i(sw=0, vel=2000, pos=STOP0 - 3000).i(sw=0, vel=2000, pos=STOP0 - 1000)
    s.i(sw=B1, pos=STOP0).mark("second")
    s.stand(STOP0, C.STAND_FRAMES - 1)
    return s


def test_arrival_is_taken_again_at_every_stand():
    s = restand_seq()
    r = play(s)
    assert r[s.marks["first"] - 1][0].arr == 0x0030 and r[s.marks["first"] - 1][0].late == 0
    assert r[s.marks["second"] - 1][0].arr == 0x0025 and r[s.marks["second"] - 1][0].late == 0
    st = r[-1][0]
    assert st.mode == Mode.M_SCORE and st.arr == 0x0025
    assert st.fast == 0 and st.score == 10_000 + 3_000 + 2_000         # R155: steady, not early


def last_stand_seq():
    """The first stand early as above; 260 creeping steps; the second stand at step
    8976: floor(8976 x 0.165792) = 1488, 1.8 s late (R155: no steady bonus). The first
    PASS_STEPS running steps take the pass (R152)."""
    s = past_pass(GC.Seq().to_run())
    s.i(8686 - 2 - PASS_STEPS, sw=0, pos=C.PASS_AT[0])
    s.i(sw=B1, vel=1000, pos=STOP0 - 5000).i(30, sw=B1, pos=STOP0 - 5000)
    s.i(260, sw=0, vel=200, pos=STOP0 - 1000)
    s.i(sw=B1, pos=STOP0).stand(STOP0, C.STAND_FRAMES - 1)
    return s


def test_arrival_on_time_needs_the_last_stand_on_time():
    r = play(last_stand_seq())
    st = r[-1][0]
    assert st.mode == Mode.M_SCORE and r[-2][0].mode == Mode.M_APPROACH
    assert (st.arr, st.late, st.fast, st.score) == (0x0018, 1, 0, 12_000)     # 10 000 + 2 000; late: no steady bonus


def still_seq(n):
    s = GC.Seq().to_run().i(sw=0, pos=STOP0 - 40)        # entry: not counted
    return s.i(n, sw=0, pos=STOP0 - 40)


@pytest.mark.parametrize("n,mode", [(599, Mode.M_APPROACH), (600, Mode.M_SCORE)])
def test_ten_seconds_standing_without_a_brake_is_judged(n, mode):
    st, out = play(still_seq(n))[-1]
    assert st.mode == mode and st.stand == 0
    if mode == Mode.M_SCORE:
        # 4 cm short: GREAT (R146); steady: +3000 (R155)
        assert out.view.banner == Banner.BN_GREAT and st.score == 10_000 and st.still == 0
    else:
        assert st.still == 599


def still_mixed_seq():
    s = GC.Seq().to_run().i(sw=0, pos=STOP0 - 40)
    s.i(300, sw=0, pos=STOP0 - 40).i(C.STAND_FRAMES - 1, sw=B1, pos=STOP0 - 40)
    s.i(sw=0, pos=STOP0 - 40).mark("a")                  # 360 still; stand cleared by release
    s.i(sw=0, vel=10, pos=STOP0 - 40).mark("moved")       # moving: cleared
    s.i(599, sw=0, pos=STOP0 - 40).mark("b").i(sw=0, pos=STOP0 - 40)
    return s


def test_ten_seconds_counts_braked_and_released_alike_and_moving_clears_it():
    s = still_mixed_seq()
    r = play(s)
    assert r[s.marks["a"] - 1][0].still == 360 and r[s.marks["a"] - 1][0].stand == 0
    assert r[s.marks["moved"] - 1][0].still == 0
    assert r[s.marks["b"] - 1][0].mode == Mode.M_APPROACH and r[-1][0].mode == Mode.M_SCORE


def still_brake_seq(n_brake):
    """550 steps standing released, then n_brake with B1: still reaches 600 at the 50th
    braked step, while stand is only 50."""
    s = GC.Seq().to_run().i(sw=0, pos=STOP0 - 40)
    return s.i(550, sw=0, pos=STOP0 - 40).i(n_brake, sw=B1, pos=STOP0 - 40)


@pytest.mark.parametrize("n_brake,mode", [(49, Mode.M_APPROACH), (50, Mode.M_SCORE)])
def test_braked_standing_counts_toward_ten_seconds(n_brake, mode):
    r = play(still_brake_seq(n_brake))
    assert r[-1][0].mode == mode
    assert r[-2][0].mode == Mode.M_APPROACH and r[-2][0].stand == n_brake - 1


def test_the_braked_stand_judges_first():
    st = play(judged(0))[-1][0]                          # B1 from the first standing step
    assert st.mode == Mode.M_SCORE                       # at 60, not 600


def crash_seq(k):
    """Before R145 this crashed into the buffer; now it latches the ATS brake past the
    platform's end and keeps driving: no crash, no effect."""
    s = leg1_seq()
    s.i(sw=0, vel=5000, pos=STOP1 + 30_000)              # M_APPROACH entry
    s.i(sw=0, vel=5000, pos=STOP1 + 30_000)              # latches
    return s.i(k, sw=0, pos=STOP1 + 30_000)


@pytest.mark.parametrize("k", [0, 57])
def test_there_is_no_crash(k):
    # standing under the latch is a braked stand: judged OVERRUN at the 60th step
    st, out = play(crash_seq(k))[-1]
    assert st.mode == Mode.M_APPROACH and st.crash == 0 and st.ovl == 1
    assert (out.view.fx_flash, out.view.fx_shake) == (0, 0)


# --------------------------------------------------------------------- ATS
# R140: the straight's limit 120, the curve's 95, the brake zone's 45
G_OVR, C_OVR, Y_OVR = 36_518_238, 28_973_148, 13_882_967   # displayed 121, 96, 46 (R22)
G_ATS, C_ATS, Y_ATS = 37_725_453, 30_180_362, 15_090_181   # 125, 100, 50


@pytest.mark.parametrize("vel,ovr,trip", [(G_OVR - 1, 0, 0), (G_OVR, 1, 0),
                                          (G_ATS - 1, 1, 0), (G_ATS, 1, 1)])
def test_ats_on_the_straight(vel, ovr, trip):
    st, out = play(GC.Seq().to_run().i(sw=0, vel=vel, pos=1000))[-1]
    assert (out.view.overspeed, out.snd.overspeed, out.ctl.ats_brake) == (ovr, ovr, trip)
    assert out.view.banner == (Banner.BN_ATS if trip else Banner.BN_NONE)


@pytest.mark.parametrize("vel,ovr,trip", [(C_OVR - 1, 0, 0), (C_OVR, 1, 0),
                                          (C_ATS - 1, 1, 0), (C_ATS, 1, 1)])
def test_ats_on_a_curve(vel, ovr, trip):
    # R140: the front of the train on curve 0 (458 752 .. 655 360 mm)
    for pos in (458_752, 655_359):
        st, out = play(GC.Seq().to_run().i(sw=0, vel=vel, pos=pos))[-1]
        assert (out.view.overspeed, out.ctl.ats_brake, out.view.limit_bcd) == (ovr, trip, 0x95)
    out = play(GC.Seq().to_run().i(sw=0, vel=C_ATS, pos=655_360))[-1][1]
    assert (out.view.overspeed, out.ctl.ats_brake) == (0, 0)


def test_ats_releases_when_no_longer_overspeed_and_costs_1000_once():
    s = leg1_seq()                                       # score 15 000 after leg 0 (R155)
    s.i(sw=0, vel=G_ATS, pos=STOP0 + 1000).i(3, sw=0, vel=G_ATS, pos=STOP0 + 2000)
    s.i(sw=0, vel=G_OVR, pos=STOP0 + 3000).mark("on")
    s.i(sw=0, vel=G_OVR - 1, pos=STOP0 + 4000).mark("off")
    r = play(s)
    assert r[s.marks["on"] - 1][0].ats == 1 and r[s.marks["off"] - 1][0].ats == 0
    assert r[s.marks["off"] - 1][0].score == 15_000 - 1_000


def test_ats_at_score_zero_stays_zero():
    st = play(GC.Seq().to_run().i(sw=0, vel=G_ATS, pos=1000))[-1][0]
    assert st.ats == 1 and st.score == 0


def test_the_caution_before_the_zone_is_advice_only():
    # R140: from 600 m to the zone, 45 is advice: no overspeed, no ATS, the track's limit
    st, out = play(GC.Seq().to_run().i(sw=0, vel=Y_ATS + 10_000, pos=STOP0 - 300_000))[-1]
    assert out.view.overspeed == 0 and st.ats == 0 and out.view.limit_bcd == 0x120
    assert out.view.aspect == Aspect.A_YELLOW


@pytest.mark.parametrize("vel,trip", [(Y_OVR - 1, 0), (Y_OVR, 1)])
def test_entering_the_brake_zone_above_45(vel, trip):
    s = GC.Seq().to_run().i(sw=0, vel=vel, pos=STOP0 - 150_001)
    s.i(sw=0, vel=vel, pos=STOP0 - 150_000)
    st = play(s)[-1][0]
    assert st.mode == Mode.M_APPROACH and st.ats == trip


@pytest.mark.parametrize("vel,trip", [(Y_ATS - 1, 0), (Y_ATS, 1)])
def test_in_the_zone_at_50(vel, trip):
    s = GC.Seq().to_run().i(sw=0, vel=Y_OVR - 1, pos=STOP0 - 150_000)
    s.i(sw=0, vel=vel, pos=STOP0 - 140_000)
    assert play(s)[-1][0].ats == trip


# ------------------------------------------------------------------- score
@pytest.mark.parametrize("pos,pts", [(799_999, 0), (800_000, 100), (999_999, 100), (1_000_000, 0)])
def test_horn_window(pos, pts):
    s = GC.Seq().to_run().i(sw=0, btnu=1, pos=pos).i(sw=0, pos=pos).i(sw=0, btnu=1, pos=pos)
    r = play(s)
    assert r[-1][0].score == pts and r[-1][1].snd.horn == 1


def smooth_leg(words):
    s = GC.Seq().to_run().i(sw=0, pos=5000)
    for w, vel in words:
        s.i(sw=w, vel=vel, pos=5000)
    s.i(sw=B1, pos=STOP0).stand(STOP0)
    return play(s)[-1][0].score


def test_smooth_bonus():
    # every leg here runs below ECO_UV: +3000 (R155)
    assert smooth_leg([]) == 15_000
    assert smooth_leg([(0x0280, 0)]) == 13_000                     # SW9+SW7 applied: gap
    assert smooth_leg([(0x0380, 0), (0x0180, 0)]) == 15_000        # B3, SW9 released first
    assert smooth_leg([(0x1400, 0)]) == 13_000                     # SW10+SW12: throttle gap
    assert smooth_leg([(EB, 100)]) == 13_000                       # EB dump while moving
    assert smooth_leg([(EB, 0)]) == 15_000                         # EB at rest


@pytest.mark.parametrize("score,rank", [(29_000, 0), (28_999, 1), (21_000, 1), (20_999, 2),      # R155
                                        (13_000, 2), (12_999, 3), (5_000, 3), (4_999, 4), (0, 4)])
def test_rank_bands(score, rank):
    assert G.rank_of(score, 0, 0) == rank
    assert G.rank_of(score, 1, 0) == 4 and G.rank_of(score, 0, 1) == 4


def test_gap_blip_is_an_event_in_driving_modes():
    s = GC.Seq().to_run().i(sw=0x0280, pos=1000).i(sw=0x0280, pos=1000)
    r = play(s)
    assert (r[-2][1].snd.gap_blip, r[-1][1].snd.gap_blip) == (1, 0)
    assert r[-1][1].view.gap_mask == 0x0100
    r = play(GC.Seq().i(sw=0x0280))
    assert r[-1][1].snd.gap_blip == 0 and r[-1][1].view.gap_mask == 0


def test_cycles_per_step_inside_the_budget():
    r = play(leg1_seq())
    cyc = [x[1].cycles for x in r]
    assert max(cyc) == G.FIXED_CYCLES + C.TICKS_PER_STEP + G.BCD_CYCLES + G.OUT_CYCLES <= 4096


# ----------------------------------------------------------- R152: timed passes
PASS0 = C.PASS_AT[0]


def _frames_for(ticks):
    """Running steps after which the clock has ticked exactly `ticks` tenths."""
    return -(-ticks * C.TENTH_CYCLES // C.FRAME_CYCLES)


def _pass_after(ticks):
    s = GC.Seq().to_run().i(_frames_for(ticks) - 1, sw=0, pos=PASS0 - 1000).mark("before")
    s.i(sw=0, pos=PASS0).mark("pass").i(60, sw=0, pos=PASS0 + 1000).mark("after")
    return s, play(s)


@pytest.mark.parametrize("ticks, ok", [(750, 1), (760, 1), (770, 1), (749, 0), (771, 0), (100, 0)])
def test_a_pass_is_on_time_within_one_second_of_zero(ticks, ok):
    s, r = _pass_after(ticks)
    st, out = r[s.marks["pass"]]
    assert st.passed == 1 and st.pass_ok == ok
    assert st.score == (C.PTS_PASS if ok else 0)
    assert out.view.banner == (Banner.BN_PASS_OK if ok else Banner.BN_PASS_MISS)


def test_the_pass_is_judged_once_and_credits_the_rest_of_the_leg():
    s, r = _pass_after(760)
    p = s.marks["pass"]
    assert r[p - 2][0].passed == 0 and r[p - 1][0].clk == 0 and r[p - 1][0].pass_ok == 1  # at 0.0
    # the rest of the leg, 71.0 s, rolls in at 16 tenths a frame
    assert r[p][0].pend > 0 and r[s.marks["after"] - 1][0].pend == 0
    assert r[s.marks["after"] - 1][0].clk >= 0x0700 and r[s.marks["after"] - 1][0].late == 0
    assert all(x[0].score == C.PTS_PASS for x in r[p:s.marks["after"]])        # judged once
    # the banner holds 2 s from the pass, then the line is clear
    s2 = GC.Seq().to_run().i(10, sw=0, pos=PASS0 - 1000).mark("p").i(C.PASS_BANNER_FRAMES + 2, sw=0, pos=PASS0 + 5000)
    r2 = play(s2)
    bans = [x[1].view.banner for x in r2[s2.marks["p"]:]]
    assert bans[:C.PASS_BANNER_FRAMES] == [Banner.BN_PASS_MISS] * C.PASS_BANNER_FRAMES
    assert bans[C.PASS_BANNER_FRAMES] == Banner.BN_NONE


def test_before_the_pass_the_readout_counts_to_the_pass_point():
    s = GC.Seq().to_run().i(sw=0, pos=PASS0 - 250_000).mark("a").i(sw=0, pos=PASS0 + 1).mark("b")
    r = play(s)
    assert r[s.marks["a"] - 1][1].view.dist_bcd == 0x0250
    assert r[s.marks["b"] - 1][1].view.dist_bcd == 0x1039        # now to STEVENS (1,039.999 m)


def test_past_pass_leaves_the_leg_as_before_r152():
    # the helper the older tests use: judged off schedule, no points, banner gone, the
    # whole 147.0 s credited, still in M_RUN
    s = past_pass(GC.Seq().to_run())
    r = play(s)
    p = s.marks["run"]                                   # the pass step
    assert s.marks["passed"] - p == PASS_STEPS and r[p - 1][0].passed == 0 and r[p][0].passed == 1 and r[p][0].pass_ok == 0
    assert r[p][1].view.banner == Banner.BN_PASS_MISS
    st, out = r[-1]
    assert st.mode == Mode.M_RUN and st.pend == 0 and st.score == 0
    assert out.view.banner == Banner.BN_NONE and r[-2][1].view.banner == Banner.BN_PASS_MISS
    # 1470 - floor(PASS_STEPS x 0.165792) = 1470 - 20 = 1450 tenths early
    n = PASS_STEPS
    assert (st.late, st.clk) == (0, G.tenths_bcd(1470 - n * C.FRAME_CYCLES // C.TENTH_CYCLES))
    assert st.clk == 0x2250
