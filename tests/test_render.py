"""Stage 0 M2/M2a: the scene (sky, hills, ground, rails, ties, grass, gantries)
and the render phases' budgets. Conditions C1..C4, C9; rulings R21..R24.

Every test that takes `p` runs under each camera candidate A, B, C (R24): the
camera must stay a pure consts.py choice."""
import numpy as np
import pytest

from densha import consts as C
from densha import hw, render, tables
from densha.fixtures import CRUISING, motion_frames

SKY = {c for _, c in C.SKY_BANDS}
GRASS = {C.COL_EMBANKMENT, C.COL_EMBANKMENT_DARK, C.COL_EMBANKMENT_FAR}
TRACK = {C.COL_RAIL, C.COL_TIE, C.COL_TIE_FAR, C.COL_BALLAST} | GRASS
TIE_PITCH = 1 << C.TIE_PITCH_LOG2
GRASS_PITCH = 1 << C.GRASS_PITCH_LOG2


@pytest.fixture(scope="module", params=sorted(tables.CAMERAS))
def p(request):
    return tables.CAMERAS[request.param]


_frames = {}


def frame(v, p):
    key = (v, p.log2_fh, p.log2_cam_h)
    if key not in _frames:
        _frames[key] = render.render(v, p)
    return _frames[key]


# ------------------------------------------------------------- C1 divider
def test_divider_exact_for_every_depth_in_range(p):
    """r_q from the bit-serial divide equals floor(2^(FH+4) / z) for every z in
    [z_min, z_far] (// is the reference only; the hardware path never uses it)."""
    num = 1 << (p.log2_fh + C.RQ_FRAC)
    for z in range(p.z_min, p.z_far + 1):
        rq, cyc = render.rq_of_depth(z, p)
        assert rq == num // z
        assert cyc == C.RQ_BITS
    assert render.rq_of_depth(p.z_min, p)[0] < (1 << C.RQ_BITS)


def test_divider_refuses_depths_outside_range(p):
    for z in (0, 1, p.z_min - 1, p.z_far + 1):
        with pytest.raises(hw.WidthError):
            render.rq_of_depth(z, p)


# ------------------------------------------------------- C2 foot on ground
def test_foot_row_is_the_ground_row_whose_depth_brackets_it(p):
    """ZLUT[f+1] < z <= ZLUT[f], f = r_q >> 4, for every z (ZLUT is floor)."""
    for z in range(p.z_min, p.z_far + 1):
        g = render.gantry_slot(z, p)
        f = g.foot - C.HORIZON_Y
        if f <= C.R_MAX:
            assert p.zlut[f + 1] < z <= p.zlut[f], z
        else:
            assert g.foot > C.VIEW_BOT


# ------------------------------------------------------------ gantries
def test_gantry_slots_suffice_for_every_phase(p):
    pitch = 1 << C.GANTRY_PITCH_LOG2
    for pos in range(0, 2 * pitch, 97):
        fr = render.frame_setup(CRUISING.replace(pos_mm=pos), p)
        zs = [g.z for g in fr.gantries if g.valid]
        assert 1 <= len(zs) <= C.GANTRY_SLOTS
        assert min(zs) >= p.z_min and max(zs) <= p.z_far
        # no visible gantry left out: the next one beyond the last live slot is culled
        assert max(zs) + pitch > p.z_far


def test_gantry_never_grows_as_it_recedes(p):
    prev = None
    for z in range(p.z_min, p.z_far + 1, 7):
        g = render.gantry_slot(z, p)
        size = (g.foot - g.top, g.outer, g.outer - g.inner)
        if prev is not None:
            assert all(a <= b for a, b in zip(size, prev)), z
        prev = size


def test_gantry_near_cull_is_off_screen(p):
    """At z_min the post's inner edge is already off both sides of the screen,
    so culling nearer gantries can never be seen."""
    assert render.gantry_slot(p.z_min, p).inner > C.CX


def test_farthest_gantry_is_not_noise(p):
    """The farthest drawn gantry is at least 6 px wide between its posts."""
    g = render.gantry_slot(p.z_far, p)
    assert 2 * g.inner - 1 >= 6


def test_off_route_end_renders(p):
    for pos in (C.ROUTE[-1].end + 1, (1 << 24) - 1):
        assert render.render(CRUISING.replace(pos_mm=pos), p).shape == (600, 800)


# ------------------------------------------------------------- C3 shake
@pytest.mark.parametrize("ctr", [0, 1])
def test_shake_never_leaves_a_table(ctr, p):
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


def test_shake_edges_repeat_the_last_scene_row(p):
    f = render.render(CRUISING.replace(fx_shake=1, frame_ctr=1), p)   # dy = +4
    for y in range(C.VIEW_BOT - C.SHAKE_DY, C.VIEW_BOT + 1):
        assert (f[y] == f[C.VIEW_BOT]).all()


# ------------------------------------------------------- C4 budgets
def test_frame_setup_budget(p):
    worst = max(render.frame_setup(v, p).cycles for v in [CRUISING] + motion_frames())
    assert worst <= C.FRAME_SETUP_BUDGET


def test_line_setup_budget(p):
    fr = render.frame_setup(CRUISING, p)
    worst = max(render.line_setup(y, fr, p).cycles for y in range(C.V_ACTIVE))
    assert 0 < worst <= C.LINE_SETUP_BUDGET


def test_stats_report_both_budgets(p):
    st = render.stats(CRUISING, p)
    assert st["frame_setup_cycles"] <= C.FRAME_SETUP_BUDGET
    assert st["line_setup_worst"] <= C.LINE_SETUP_BUDGET


# ------------------------------------------------- widths & determinism
def test_every_pixel_is_12_bit(p):
    f = frame(CRUISING, p)
    assert f.shape == (C.V_ACTIVE, C.H_ACTIVE)
    assert f.min() >= 0 and f.max() <= 0xFFF


def test_render_is_deterministic(p):
    assert (render.render(CRUISING, p) == frame(CRUISING, p)).all()


# ------------------------------------------------------- geometry (C9)
def test_ground_rows_mirror_symmetric_about_400(p):
    g = frame(CRUISING, p)[C.HORIZON_Y + 1:C.VIEW_BOT + 1]
    assert (g[:, 1:400][:, ::-1] == g[:, 401:800]).all()


def test_rails_meet_at_vanishing_point(p):
    """Least-squares line through the left rail's centre over rows 300..499,
    extended to offset 0, lands within 2 px of (400, 240)."""
    f = frame(CRUISING, p)
    ys, offs = [], []
    for y in range(300, C.VIEW_BOT + 1):
        cols = np.nonzero(f[y, :C.CX] == C.COL_RAIL)[0]
        ys.append(y)
        offs.append(C.CX - cols.mean() + 0.5)     # pixel centre to continuous offset
    slope, icpt = np.polyfit(offs, ys, 1)
    assert abs(icpt - C.HORIZON_Y) <= 2
    first = np.nonzero(f[C.HORIZON_Y + 1] == C.COL_RAIL)[0]
    assert len(first) and all(abs(c - C.CX) <= 2 for c in first)


def test_visor_and_shelf_hold_no_scene(p):
    f = frame(CRUISING, p)
    for rows in (f[:C.VIEW_TOP], f[C.SHELF_TOP:]):
        assert not (set(np.unique(rows).tolist()) & (SKY | TRACK | {C.COL_HILL, C.COL_GANTRY}))


def test_viewport_holds_sky_above_and_ground_below(p):
    f = frame(CRUISING, p)
    assert set(np.unique(f[C.VIEW_TOP]).tolist()) & SKY
    assert set(np.unique(f[C.VIEW_BOT]).tolist()) <= TRACK | {C.COL_GANTRY}   # B, C: ballast fills it


# ------------------------------------------------------------- motion
def _ground(f):
    return f[C.HORIZON_Y + 1:C.VIEW_BOT + 1]


def _shift(p, d):
    return render.render(CRUISING.replace(pos_mm=CRUISING.pos_mm + d), p)


def test_one_gantry_pitch_reproduces_the_frame(p):
    assert (frame(CRUISING, p) == _shift(p, 1 << C.GANTRY_PITCH_LOG2)).all()


@pytest.mark.parametrize("pitch,colours", [
    (TIE_PITCH, {C.COL_TIE, C.COL_BALLAST}),
    (GRASS_PITCH, {C.COL_EMBANKMENT, C.COL_EMBANKMENT_DARK}),
])
def test_one_pitch_reproduces_the_layer_and_half_does_not(p, pitch, colours):
    """Ties (R23) and grass bands (R21): +1 pitch gives the same layer outside
    gantries; +half a pitch moves it. (The grass pitch is a multiple of the tie
    pitch, so the grass check covers the whole ground; the tie check leaves the
    grass out, since one tie pitch moves the grass by a quarter band.)"""
    g0 = _ground(frame(CRUISING, p))
    g1 = _ground(_shift(p, pitch))
    gh = _ground(_shift(p, pitch >> 1))
    clear = (g0 != C.COL_GANTRY) & (g1 != C.COL_GANTRY) & (gh != C.COL_GANTRY)
    if pitch < GRASS_PITCH:
        clear &= ~np.isin(g0, list(GRASS)) & ~np.isin(g1, list(GRASS))
    assert (g0[clear] == g1[clear]).all()
    layer = clear & np.isin(g0, list(colours))
    assert not (g0[layer] == gh[layer]).all()


def _row_regs(p, pos, rows):
    fr = render.frame_setup(CRUISING.replace(pos_mm=pos), p)
    return [render.line_setup(C.HORIZON_Y + r, fr, p) for r in rows]


def test_far_bed_and_far_grass_are_static(p):
    tie_rows = range(1, C.R_TIE_MIN)
    grass_rows = range(1, C.R_GRASS_MIN)
    ref_t = ref_g = None
    for k in range(16):
        pos = CRUISING.pos_mm + 389 * k
        t = [(lr.rail_in, lr.rail_out, lr.tie_off, lr.bal_off, lr.far_bed, lr.tie_on)
             for lr in _row_regs(p, pos, tie_rows)]
        g = [lr.grass for lr in _row_regs(p, pos, grass_rows)]
        assert not any(x[-1] for x in t)
        assert set(g) == {C.COL_EMBANKMENT_FAR}
        ref_t = ref_t or t
        ref_g = ref_g or g
        assert t == ref_t and g == ref_g


def test_ties_and_grass_sampled_from_their_first_rows(p):
    for lr in _row_regs(p, CRUISING.pos_mm, range(1, C.R_MAX + 1)):
        phase = p.zlut[lr.r] + CRUISING.pos_mm
        if lr.r >= C.R_TIE_MIN:
            assert lr.tie_on == (((phase >> C.TIE_LEN_LOG2) & 3) == 0)
        if lr.r >= C.R_GRASS_MIN:
            dark = (phase >> (C.GRASS_PITCH_LOG2 - 1)) & 1
            assert lr.grass == (C.COL_EMBANKMENT_DARK if dark else C.COL_EMBANKMENT)


def test_ties_cover_a_quarter_of_the_pitch(p):
    on = sum(1 for d in range(0, TIE_PITCH, 8)
             if ((d >> C.TIE_LEN_LOG2) & 3) == 0)
    assert on * 4 == TIE_PITCH >> 3


def test_motion_frames_advance_by_one_frame_of_85_kmh():
    fs = motion_frames(step=1)
    steps = [b.pos_mm - a.pos_mm for a, b in zip(fs, fs[1:])]
    assert all(s in (391, 392) for s in steps)


# --------------------------------------------------------- N3 saturation
def test_saturated_post_is_culled_not_narrowed(p):
    rq = (1 << C.RQ_BITS) - 1
    # smallest lateral whose outer edge passes column offset 2047 on this camera
    big = ((2048 << (p.log2_cam_h + C.RQ_FRAC)) + rq - 1) // rq - C.GANTRY_HALF_W
    assert render._obj_lateral(big + C.GANTRY_HALF_W, rq, p) == render.COL_SAT
    inner, outer = render._post(big, C.GANTRY_HALF_W, rq, p)
    assert inner == outer                                  # empty interval: nothing drawn


def test_saturated_rail_is_culled():
    rin, rout = render.rail_span(1 << 13, (1 << 13) + 64, C.R_MAX, 10)
    assert rin == rout
    rin, rout = render.rail_span(100, 100, 1, 10)          # sub-pixel rail: 1 px wide
    assert rout == rin + 1
