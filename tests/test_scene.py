"""Stage 0 M3: platform, chevron stop line, whistle signs, departure shutter,
flash, and what the picture does off the booked path. Runs under every
camera candidate (R24); camera C is the default."""
import numpy as np
import pytest

from densha import consts as C
from densha import hw, render, tables
from densha.fixtures import CRUISING, STATION_STOP, motion_frames
from densha.view import Mode

PLATFORM = {C.COL_PLATFORM, C.COL_WALL, C.COL_YELLOW, C.COL_CHEV_RED, C.COL_CHEV_WHITE}
CHEV = {C.COL_CHEV_RED, C.COL_CHEV_WHITE}
SIGN = {C.COL_SIGN_POST, C.COL_SIGN_BOARD}
LOCAL = C.ROUTE[1]
STOP1 = C.ROUTE[2]


@pytest.fixture(scope="module", params=sorted(tables.CAMERAS))
def p(request):
    return tables.CAMERAS[request.param]


def colours(f):
    return set(np.unique(f).tolist())


# --------------------------------------------------------------- platform
def test_station_stop_draws_every_platform_part(p):
    f = render.render(STATION_STOP, p)
    assert PLATFORM <= colours(f)


def test_platform_is_right_of_the_centre_only(p):
    f = render.render(STATION_STOP, p)
    assert not (colours(f[:, :C.CX]) & PLATFORM)


def test_platform_alongside_runs_off_the_right_edge(p):
    """8 m short of the line the platform's near end is behind the camera: the
    wall or top reaches column 799 in the lowest rows that show the platform."""
    f = render.render(STATION_STOP, p)
    right = f[C.HORIZON_Y + 1:C.VIEW_BOT + 1, C.H_ACTIVE - 1]
    assert set(right.tolist()) & {C.COL_WALL, C.COL_PLATFORM, C.COL_YELLOW}


def test_platform_top_rows_hand_computed():
    """Camera C, by hand: FH = 2^20, the top plane's depth is (2^20 // r) >> 1.
    8 m short of STEVENS the platform's far end is 38 000 mm ahead (R145: it ends
    30 m past the line); the first row with (2^20 // r) >> 1 <= 38 000 is r = 14
    (37 449; r = 13 gives 40 329), so the top starts at row 254. 20 m short of its near end the top spans
    z 20 000 .. 180 000 mm: r = 3 (174 762) .. r = 26 (20 164), rows 243..266."""
    f = render.render(STATION_STOP)
    assert f[254, 500] == C.COL_PLATFORM and f[253, 500] not in PLATFORM
    v = CRUISING.replace(pos_mm=STOP1.start - 20_000)
    f = render.render(v)
    assert f[243, 430] in (C.COL_PLATFORM, C.COL_YELLOW)
    assert f[242, 430] not in PLATFORM
    assert f[266, 600] == C.COL_PLATFORM
    assert f[267, 600] not in PLATFORM


def test_chevron_rows_bracket_the_sight_depth(p):
    f = render.render(STATION_STOP, p)
    fr = render.frame_setup(STATION_STOP, p)
    rows = [y for y in range(C.V_ACTIVE) if colours(f[y]) & CHEV]
    assert rows
    for y in rows:
        zt = p.zlut[y - C.HORIZON_Y] >> C.PLATFORM_PLANE_SHIFT
        assert abs(zt - (fr.pf.z_s + C.STOP_SIGHT_Z)) <= C.CHEV_HALF     # R25
    for y in rows:
        assert colours(f[y]) >= CHEV          # both colours in every chevron row


def test_no_chevron_on_a_passed_local(p):
    v = CRUISING.replace(pos_mm=LOCAL.start + 20_000)
    f = render.render(v, p)
    assert {C.COL_PLATFORM, C.COL_WALL} & colours(f)
    assert not (colours(f) & CHEV)


def test_platform_selection_is_the_first_whose_far_end_is_ahead():
    for i, pf in enumerate(C.ROUTE):
        fr = render.frame_setup(CRUISING.replace(pos_mm=pf.end - 1))
        assert fr.pf.valid and fr.pf.index == i
        if i + 1 < len(C.ROUTE):
            fr = render.frame_setup(CRUISING.replace(pos_mm=pf.end))
            assert fr.pf.index == i + 1


def test_origin_at_pos_zero():
    """A game starts at 0 on the origin's stop line; nothing sits behind it."""
    fr = render.frame_setup(CRUISING.replace(pos_mm=0))
    assert fr.pf.index == 0 and fr.pf.z_a == 0 and fr.pf.z_s == 0


def test_beyond_the_last_station_nothing_is_placed(p):
    for pos in (C.ROUTE[-1].end, C.ROUTE[-1].end + 1, (1 << 24) - 1):
        v = CRUISING.replace(pos_mm=pos)
        fr = render.frame_setup(v, p)
        assert not fr.pf.valid and not fr.sign.valid
        f = render.render(v, p)
        assert not (colours(f) & (PLATFORM | SIGN))
        assert C.COL_RAIL in colours(f)


def test_right_posts_stand_on_the_platform(p):
    fr = render.frame_setup(STATION_STOP.replace(pos_mm=STOP1.start + 50_000), p)
    on = [g for g in fr.gantries if g.valid and fr.pf.z_a <= g.z <= fr.pf.z_b]
    assert on
    for g in on:
        assert g.foot_r == C.HORIZON_Y + (g.rq >> (C.RQ_FRAC + C.PLATFORM_PLANE_SHIFT))
        assert g.foot_r < g.foot


# ------------------------------------------------------------- whistle sign
def test_whistle_sign_drawn_on_the_left(p):
    v = CRUISING.replace(pos_mm=C.WHISTLE[0] - 40_000)
    f = render.render(v, p)
    assert SIGN <= colours(f[:, :C.CX])
    assert not (colours(f[:, C.CX:]) & SIGN)


def test_whistle_sign_culled_outside_divider_range(p):
    for d in (p.z_min - 1, p.z_far + 1, 0):
        fr = render.frame_setup(CRUISING.replace(pos_mm=C.WHISTLE[0] - d), p)
        assert not fr.sign.valid
    fr = render.frame_setup(CRUISING.replace(pos_mm=C.WHISTLE[0] - p.z_min), p)
    assert fr.sign.valid
    assert fr.sign.inner > C.CX            # nearest drawn sign is already off-screen


def test_sign_passed_is_gone(p):
    before = render.render(CRUISING.replace(pos_mm=C.WHISTLE[0] - 10_000), p)
    after = render.render(CRUISING.replace(pos_mm=C.WHISTLE[0] + 1), p)
    assert colours(before) & SIGN
    assert not (colours(after) & SIGN)


# ------------------------------------------------------------ shutter (R18)
@pytest.mark.parametrize("wipe", [0, 1, 2, 300, 599, 600, 601, 1023])
def test_wipe_opens_from_the_centre(wipe):
    full = render.render(CRUISING)
    f = render.render(CRUISING.replace(wipe=wipe))
    half = wipe >> 1
    lo, hi = C.WIPE_CENTRE - half, C.WIPE_CENTRE + half
    for y in range(C.V_ACTIVE):
        if lo <= y < hi:
            assert (f[y] == full[y]).all(), y
        elif lo - C.WIPE_EDGE_ROWS <= y < lo or hi <= y < hi + C.WIPE_EDGE_ROWS:
            assert (f[y] == C.COL_GOLD).all(), y
        else:
            assert (f[y] == C.COL_SHUTTER).all(), y
    if wipe <= 1:
        assert not any((f[y] == full[y]).all() for y in range(C.V_ACTIVE))
    if wipe >= 600:
        assert (f == full).all()


def test_calib_ignores_wipe():
    v = CRUISING.replace(mode=Mode.M_CALIB)
    assert (render.render(v.replace(wipe=0)) == render.render(v.replace(wipe=600))).all()


# ------------------------------------------------------------------- flash
def test_flash_forces_red_on_its_phase():
    on = CRUISING.replace(fx_flash=1, frame_ctr=0b100)
    off = CRUISING.replace(fx_flash=1, frame_ctr=0b000)
    f = render.render(on)
    assert ((f & 0xF00) == 0xF00).all()
    assert ((f & 0x0FF) == (render.render(CRUISING) & 0x0FF)).all()
    assert (render.render(off) == render.render(CRUISING)).all()


# ------------------------------------------------------------ budgets (C4)
@pytest.mark.parametrize("name,v", [("cruising", CRUISING), ("station", STATION_STOP),
                                    ("sign", CRUISING.replace(pos_mm=C.WHISTLE[0] - 40_000))])
def test_budgets_with_platform_and_sign(p, name, v):
    st = render.stats(v, p)
    assert st["frame_setup_cycles"] <= C.FRAME_SETUP_BUDGET
    assert st["line_setup_worst"] <= C.LINE_SETUP_BUDGET


def test_chevron_accumulator_driven_to_its_extreme(p):
    """C10/N5: put the sight at the deepest top-plane row (r = 1, z_t = 2^19 on
    camera C) so the accumulator reaches -CX * z_t at column 0. The render's own
    width check passes, and the same value with one more bit of lateral raises."""
    zt = p.zlut[1] >> C.PLATFORM_PLANE_SHIFT
    v = STATION_STOP.replace(pos_mm=STOP1.stop_line - (zt - C.STOP_SIGHT_Z))
    fr = render.frame_setup(v, p)
    lr = render.line_setup(C.HORIZON_Y + 1, fr, p)
    assert lr.chev_on and lr.zt == zt
    render.render(v, p)                                   # the checked width holds
    hw.check_array(np.array([-C.CX * zt], dtype=np.int64), C.ACC_BITS, signed=True)


def test_accumulator_width_is_tight_over_the_cameras():
    """ACC_BITS is set by the deepest camera (A and C, z_t = 2^19): one more bit
    of lateral there raises."""
    zt = max(q.zlut[1] >> C.PLATFORM_PLANE_SHIFT for q in tables.CAMERAS.values())
    extreme = np.array([-C.CX * zt], dtype=np.int64)
    hw.check_array(extreme, C.ACC_BITS, signed=True)
    with pytest.raises(hw.WidthError):
        hw.check_array(extreme * 2, C.ACC_BITS, signed=True)


def test_motion_sheet_steps_eight_frames():
    fs = motion_frames(step=8)
    steps = [b.pos_mm - a.pos_mm for a, b in zip(fs, fs[1:])]
    assert all(3130 <= s <= 3132 for s in steps)


# ----------------------------------------------- N1 painter's order (R29)
def _without_far_gantries(v, p):
    fr = render.frame_setup(v, p)
    fr.gantries = [g if not g.behind_pf else render._EMPTY_GANTRY for g in fr.gantries]
    return render.render_regs(fr, p)


def _far_gantry_over_platform(v, p):
    f = render.render(v, p)
    ref = _without_far_gantries(v, p)
    over = (f != ref) & np.isin(ref, [C.COL_WALL, C.COL_PLATFORM, C.COL_YELLOW,
                                       C.COL_CHEV_RED, C.COL_CHEV_WHITE])
    return int(over.sum())


def test_far_gantry_behind_platform_reviewer_case():
    v = CRUISING.replace(pos_mm=2_374_500)
    fr = render.frame_setup(v)
    assert any(g.behind_pf for g in fr.gantries)
    assert _far_gantry_over_platform(v, tables.DEFAULT) == 0


def test_far_gantries_never_paint_over_the_platform_on_the_approach():
    p = tables.DEFAULT
    for pos in range(STOP1.start - 150_000, STOP1.end, 1_500):
        assert _far_gantry_over_platform(CRUISING.replace(pos_mm=pos), p) == 0, pos


def test_behind_flag_only_beyond_the_far_end():
    fr = render.frame_setup(STATION_STOP)
    for g in fr.gantries:
        if g.valid:
            assert g.behind_pf == (g.z > fr.pf.z_b)


def test_far_gantries_still_drawn_above_the_horizon():
    """Moving far gantries under the platform must not drop their upper parts:
    above the horizon (where no platform is) they draw as before."""
    v = CRUISING.replace(pos_mm=2_374_500)
    p = tables.DEFAULT
    f = render.render(v, p)
    ref = _without_far_gantries(v, p)
    sky = slice(C.VIEW_TOP, C.HORIZON_Y + 1)
    assert ((f[sky] != ref[sky]) & (f[sky] == C.COL_GANTRY)).any()
