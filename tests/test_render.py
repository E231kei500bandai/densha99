"""Stage 0 M2: the scene (sky, hills, ground, rails, ties, gantries) and the
render phases' budgets. Conditions C1..C4, C9 of the Stage 0 approval."""
import numpy as np
import pytest

from densha import consts as C
from densha import hw, render, tables
from densha.fixtures import CRUISING, motion_frames
from densha.view import View, Mode

P = tables.DEFAULT
SKY = {c for _, c in C.SKY_BANDS}
TRACK = {C.COL_RAIL, C.COL_TIE, C.COL_TIE_FAR, C.COL_BALLAST, C.COL_EMBANKMENT}


@pytest.fixture(scope="module")
def cruising():
    return render.render(CRUISING)


# ------------------------------------------------------------- C1 divider
def test_divider_exact_for_every_depth_in_range():
    """r_q from the bit-serial divide equals floor(2^24 / z) for every z from
    Z_MIN to Z_FAR (// is the reference only; the hardware path never uses it)."""
    num = 1 << (P.log2_fh + C.RQ_FRAC)
    for z in range(C.Z_MIN, C.Z_FAR + 1):
        rq, cyc = render.rq_of_depth(z, P)
        assert rq == num // z
        assert cyc == C.RQ_BITS
    assert render.rq_of_depth(C.Z_MIN, P)[0] < (1 << C.RQ_BITS)


@pytest.mark.parametrize("z", [0, 1, C.Z_MIN - 1, C.Z_FAR + 1])
def test_divider_refuses_depths_outside_range(z):
    with pytest.raises(hw.WidthError):
        render.rq_of_depth(z, P)


def test_alt_camera_divider_matches_reference():
    pa = tables.build_params(log2_cam_h=10)
    num = 1 << (pa.log2_fh + C.RQ_FRAC)
    for z in range(pa.z_min, pa.z_far + 1, 13):
        assert render.rq_of_depth(z, pa)[0] == num // z


# ------------------------------------------------------- C2 foot on ground
def test_foot_row_is_the_ground_row_whose_depth_brackets_it():
    """ZLUT[f+1] < z <= ZLUT[f], f = r_q >> 4, for every z (ZLUT is floor)."""
    for z in range(C.Z_MIN, C.Z_FAR + 1):
        g = render.gantry_slot(z, P)
        f = g.foot - C.HORIZON_Y
        if f <= C.R_MAX:
            assert P.zlut[f + 1] < z <= P.zlut[f], z
        else:
            assert g.foot > C.VIEW_BOT


# ------------------------------------------------------------ gantries
def test_gantry_slots_suffice_for_every_phase():
    pitch = 1 << C.GANTRY_PITCH_LOG2
    for pos in range(0, 2 * pitch, 97):
        fr = render.frame_setup(CRUISING.replace(pos_mm=pos), P)
        zs = [g.z for g in fr.gantries if g.valid]
        assert 1 <= len(zs) <= C.GANTRY_SLOTS
        assert min(zs) >= C.Z_MIN and max(zs) <= C.Z_FAR
        # no visible gantry left out: the next one beyond the last slot is culled
        assert max(zs) + pitch > C.Z_FAR or len(zs) == C.GANTRY_SLOTS


def test_gantry_never_grows_as_it_recedes():
    prev = None
    for z in range(C.Z_MIN, C.Z_FAR + 1, 7):
        g = render.gantry_slot(z, P)
        size = (g.foot - g.top, g.outer, g.outer - g.inner)
        if prev is not None:
            assert all(a <= b for a, b in zip(size, prev)), z
        prev = size


def test_gantry_near_cull_is_off_screen():
    """At Z_MIN the post's inner edge is already off both sides of the screen,
    so culling nearer gantries can never be seen."""
    g = render.gantry_slot(C.Z_MIN, P)
    assert g.inner > C.CX


def test_off_route_end_renders():
    for pos in (C.ROUTE[-1].end + 1, (1 << 24) - 1):
        f = render.render(CRUISING.replace(pos_mm=pos))
        assert f.shape == (600, 800)


# ------------------------------------------------------------- C3 shake
@pytest.mark.parametrize("ctr", [0, 1])
@pytest.mark.parametrize("cam", [11, 10])
def test_shake_never_leaves_a_table(ctr, cam):
    p = tables.build_params(log2_cam_h=cam)
    v = CRUISING.replace(fx_shake=1, frame_ctr=ctr)
    fr = render.frame_setup(v, p)
    assert fr.dy in (C.SHAKE_DY, -C.SHAKE_DY)
    for y in range(C.V_ACTIVE):
        lr = render.line_setup(y, fr, p)       # hw.rom() raises on a bad index
        if lr.band == render.BAND_GROUND:
            assert 1 <= lr.r <= C.R_MAX
        if lr.band in (render.BAND_SKY, render.BAND_GROUND):
            assert C.VIEW_TOP <= lr.ys <= C.VIEW_BOT
    render.render(v, p)


def test_shake_edges_repeat_the_last_scene_row():
    v = CRUISING.replace(fx_shake=1, frame_ctr=1)          # dy = +4: scene moves up
    f = render.render(v)
    for y in range(C.VIEW_BOT - C.SHAKE_DY, C.VIEW_BOT + 1):
        assert (f[y] == f[C.VIEW_BOT]).all()


# ------------------------------------------------------- C4 budgets
def test_frame_setup_budget():
    worst = max(render.frame_setup(v, P).cycles for v in [CRUISING] + motion_frames())
    assert worst <= C.FRAME_SETUP_BUDGET


def test_line_setup_budget():
    fr = render.frame_setup(CRUISING, P)
    worst = max(render.line_setup(y, fr, P).cycles for y in range(C.V_ACTIVE))
    assert 0 < worst <= C.LINE_SETUP_BUDGET


def test_stats_report_both_budgets():
    st = render.stats(CRUISING)
    assert st["frame_setup_cycles"] <= C.FRAME_SETUP_BUDGET
    assert st["line_setup_worst"] <= C.LINE_SETUP_BUDGET


# ------------------------------------------------- widths & determinism
def test_every_pixel_is_12_bit(cruising):
    assert cruising.shape == (C.V_ACTIVE, C.H_ACTIVE)
    assert cruising.min() >= 0 and cruising.max() <= 0xFFF


def test_render_is_deterministic(cruising):
    assert (render.render(CRUISING) == cruising).all()


# ------------------------------------------------------- geometry (C9)
def test_ground_rows_mirror_symmetric_about_400(cruising):
    g = cruising[C.HORIZON_Y + 1:C.VIEW_BOT + 1]
    left = g[:, 1:400][:, ::-1]           # cols 399..1
    right = g[:, 401:800]                 # cols 401..799
    assert (left == right).all()


def test_rails_meet_at_vanishing_point(cruising):
    """Least-squares line through the left rail's centre over rows 300..499,
    extended to offset 0, lands within 2 px of (400, 240)."""
    ys, offs = [], []
    for y in range(300, C.VIEW_BOT + 1):
        cols = np.nonzero(cruising[y, :C.CX] == C.COL_RAIL)[0]
        ys.append(y)
        offs.append(C.CX - cols.mean() + 0.5)     # pixel centre to continuous offset
    slope, icpt = np.polyfit(offs, ys, 1)
    assert abs(icpt - C.HORIZON_Y) <= 2
    first = np.nonzero(cruising[C.HORIZON_Y + 1] == C.COL_RAIL)[0]
    assert len(first) and all(abs(c - C.CX) <= 2 for c in first)


def test_visor_and_shelf_hold_no_scene(cruising):
    for rows in (cruising[:C.VIEW_TOP], cruising[C.SHELF_TOP:]):
        assert not (set(np.unique(rows).tolist()) & (SKY | TRACK | {C.COL_HILL, C.COL_GANTRY}))


def test_viewport_holds_sky_above_and_ground_below(cruising):
    assert set(np.unique(cruising[C.VIEW_TOP:C.VIEW_TOP + 1]).tolist()) & SKY
    assert C.COL_EMBANKMENT in cruising[C.VIEW_BOT]


# ------------------------------------------------------------- motion
def _ground_without_gantries(f):
    g = f[C.HORIZON_Y + 1:C.VIEW_BOT + 1].copy()
    return g


def test_one_gantry_pitch_reproduces_the_frame():
    a = render.render(CRUISING)
    b = render.render(CRUISING.replace(pos_mm=CRUISING.pos_mm + (1 << C.GANTRY_PITCH_LOG2)))
    assert (a == b).all()


def test_one_tie_pitch_reproduces_the_ground_and_half_does_not():
    base = render.render(CRUISING)
    one = render.render(CRUISING.replace(pos_mm=CRUISING.pos_mm + (1 << C.TIE_PITCH_LOG2)))
    half = render.render(CRUISING.replace(pos_mm=CRUISING.pos_mm + (1 << (C.TIE_PITCH_LOG2 - 1))))
    g0, g1, gh = (_ground_without_gantries(f) for f in (base, one, half))
    mask = (g0 != C.COL_GANTRY) & (g1 != C.COL_GANTRY) & (gh != C.COL_GANTRY)
    assert (g0[mask] == g1[mask]).all()
    assert not (g0[mask] == gh[mask]).all()


def test_far_bed_is_static_below_r_tie_min():
    rows = []
    for k in range(16):
        v = CRUISING.replace(pos_mm=CRUISING.pos_mm + 137 * k)
        fr = render.frame_setup(v, P)
        regs = []
        for r in range(1, C.R_TIE_MIN):
            lr = render.line_setup(C.HORIZON_Y + r, fr, P)
            assert not lr.tie_on
            regs.append((lr.rail_in, lr.rail_out, lr.tie_off, lr.bal_off, lr.far_bed))
        rows.append(regs)
    assert all(r == rows[0] for r in rows)


def test_ties_are_sampled_from_r_tie_min():
    fr = render.frame_setup(CRUISING, P)
    for r in range(C.R_TIE_MIN, C.R_MAX + 1):
        lr = render.line_setup(C.HORIZON_Y + r, fr, P)
        expect = not ((P.zlut[r] + CRUISING.pos_mm) >> C.TIE_BIT) & 1
        assert lr.tie_on == expect


def test_motion_frames_advance_by_one_frame_of_85_kmh():
    fs = motion_frames()
    steps = [b.pos_mm - a.pos_mm for a, b in zip(fs, fs[1:])]
    assert all(s in (391, 392) for s in steps)
