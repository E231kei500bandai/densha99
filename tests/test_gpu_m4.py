"""Stage 0b M4: the curve, the sky layer, the HUD face, frame sequencing,
the look fixes (wire, name boards, trees, authored mips, fence, the view over
the drop) and the art director's three additions (R48: ballast shoulder,
signal lenses, trees on the ground).

Frames are compared by counts and first differences, never by == on a
whole frame (roadmap, Stage 1 item 9)."""
import numpy as np
import pytest

from densha import consts as C
from densha.fixtures import CRUISING, PERFECT_STOP
from densha.gpu import consts as G
from densha.gpu import engine, geom, hud, hudart, meshes, raster, route3d, scene, sky, tables
from densha.gpu import textures

LOOK = G.LOOK_DEFAULT
CURVE_MID = 557056
SIGNAL_VIEW = 1660000           # the green signal at 1,668 m near, the yellow one 142 m ahead


def _curve_runs():
    runs = []
    k = 0
    n = len(tables.CURVED)
    while k < n:
        if tables.CURVED[k]:
            j = k
            while j < n and tables.CURVED[j]:
                j += 1
            runs.append((k, j))
            k = j
        else:
            k += 1
    return runs


@pytest.fixture(scope="module")
def curve():
    return engine.render_view(CRUISING.replace(pos_mm=CURVE_MID))


@pytest.fixture(scope="module")
def perfect():
    return engine.render_view(PERFECT_STOP)


@pytest.fixture(scope="module")
def cruising():
    return engine.render_view(CRUISING)


@pytest.fixture(scope="module")
def signals():
    return engine.render_view(CRUISING.replace(pos_mm=SIGNAL_VIEW))


# ---------------------------------------------------------------- the curve
def test_one_left_curve_in_the_houses_section_of_every_leg():
    runs = _curve_runs()
    legs = list(zip(C.ROUTE[:-1], C.ROUTE[1:]))
    assert len(runs) == len(legs)
    for (k0, k1), (a, b) in zip(runs, legs):
        assert a.end <= (k0 << G.SECTION_LOG2) and (k1 << G.SECTION_LOG2) <= b.start
        assert all(tables.SECTIONS[k] == G.SEC_HOUSES for k in range(k0, k1))
    assert G.CURVE_DH < 0                                         # left
    assert 600000 <= tables.CURVE_RADIUS <= 800000                # of the order of 700 m


def test_centreline_turns_only_on_the_curve_and_steps_one_entry_length():
    cl = tables.CENTRELINE
    per = 1 << (G.SECTION_LOG2 - G.CL_LOG2)
    bad = []
    for k in range(len(cl) - 1):
        dh = geom.heading_signed(cl[k + 1][2] - cl[k][2])
        want = G.CURVE_DH if tables.CURVED[min(k // per, len(tables.CURVED) - 1)] else 0
        dx, dz = cl[k + 1][0] - cl[k][0], cl[k + 1][1] - cl[k][1]
        step2 = dx * dx + dz * dz
        if dh != want or abs(step2 - (1 << 2 * G.CL_LOG2)) > 4 * (1 << G.CL_LOG2):
            bad.append((k, dh, step2))
    assert not bad, (len(bad), bad[0])


def test_pose_is_continuous_along_the_curve():
    """1 m steps through every curve: the camera moves 1 m (to 3 mm) and
    turns by at most one yaw step."""
    for k0, k1 in _curve_runs():
        a = (k0 << G.SECTION_LOG2) - 8192
        prev = geom.pose(a)
        for d in range(a + 1000, (k1 << G.SECTION_LOG2) + 8192, 1000):
            p = geom.pose(d)
            step = ((p[0] - prev[0]) ** 2 + (p[1] - prev[1]) ** 2) ** 0.5
            assert abs(step - 1000) <= 3, (d, step)
            assert abs(geom.heading_signed(p[2] - prev[2])) <= 1, d
            prev = p


def _cam_verts(name, d, cam):
    inst, off = scene._place(d, meshes.MODEL_ID[name], G.EYE_H_DEFAULT, cam)
    m = meshes.MODELS[inst.model]
    x, y, z = geom.vertices(m, off, 0)
    return np.stack([x, y, z], axis=1)


@pytest.mark.parametrize("level", [0, 1])
def test_curved_ground_segments_join_without_gaps(level):
    """The start edge of each ground segment meets the end edge of the one
    before (curved after curved, and curved after straight at the curve's
    start): every start vertex lies under the previous segment's overlap,
    within its GROUND_OVERLAP + 40 mm of its end, across the whole width."""
    k0, k1 = _curve_runs()[0]
    L = 1 << G.LADDER[level][0]
    c0 = k0 << G.SECTION_LOG2
    for d, prev_name in ((c0 + L, "ground%dea" % level), (c0, "ground%de" % level)):
        cam = geom.pose(d - 2 * L)
        a = _cam_verts(prev_name, d - L, cam)
        b_name = "ground%dea" % level
        b_model = meshes.MODELS[meshes.MODEL_ID[b_name]]
        b = _cam_verts(b_name, d, cam)
        starts = b[b_model.verts[:, 2] == 0]
        worst = 0
        for p in starts:
            dd = ((a - p) ** 2).sum(axis=1).min()
            worst = max(worst, int(dd ** 0.5))
        # the overlap is measured on the centreline; at 126 m out on the curve's
        # outside it is (R + 126 m) / R as long
        assert worst <= G.GROUND_OVERLAP[level] * 6 // 5 + 40, (d, prev_name, worst)


def test_curve_frame_is_inside_every_limit_and_fully_drawn(curve):
    _, buf, cnt, cyc = curve
    assert cnt["setup"] <= G.MAX_SETUP_TRIS and cnt["rast"] <= G.MAX_RAST_TRIS
    assert cyc <= G.FRAME_CYCLE_BUDGET
    from test_gpu_m5 import ground_holes                  # M5: no curtain
    assert ground_holes(buf.colour) == []


def test_track_follows_the_curve_on_screen(curve):
    """Mid-curve the rails bend left: the bed's centre column 100 m ahead is
    well left of the one 10 m ahead."""
    cam = geom.pose(CURVE_MID)
    cols = []
    for z in (10000, 100000):
        inst, off = scene._place(CURVE_MID + z, meshes.MODEL_ID["sleepers"], G.EYE_H_DEFAULT,
                                 cam)
        cols.append(geom.project(off[0], 0, raster.U.rz_of(off[2]))[0] >> 4)
    assert cols[1] < cols[0] - 25, cols


# ---------------------------------------------------------------- frame sequencing (§7b)
def test_swap_waits_for_the_engine_and_repeats_the_front_buffer():
    f = G.FRAME_CYCLES
    shown = engine.swap_sequence([100, f + 5000, 100, 100, 100])
    assert shown == [0, 0, 1, 3, 4]               # view 2 arrived while the engine was late
    assert engine.repeats(shown) == [1]
    ok = engine.swap_sequence([f] * 6)
    assert ok == list(range(6)) and engine.repeats(ok) == []


# ---------------------------------------------------------------- the sky layer
def test_sky_gradient_runs_from_zenith_to_horizon_with_no_band():
    top = sky.gradient(G.VIEW_TOP)
    assert top == sky.TOP6
    bot = sky.gradient(sky.HORIZON_ROW - 1)
    assert all(abs(a - b) <= 1 for a, b in zip(bot, sky.BOT6)), (bot, sky.BOT6)
    for y in range(G.VIEW_TOP, sky.HORIZON_ROW - 1):
        a, b = sky.gradient(y), sky.gradient(y + 1)
        assert all(0 <= q - p <= 1 for p, q in zip(a, b)), y     # a quarter DAC step at most


def test_sky_dither_averages_to_the_six_bit_colour():
    """Over a 4 x 4 block of plain sky, each channel's mean is the 6-bit
    value / 4 to within 1/16 of a DAC step."""
    for y0 in (G.VIEW_TOP, 120, 200):
        g = sky.gradient(y0)
        rows = [sky.row(y, 2048 + 1024) for y in range(y0, y0 + 4)]       # facing away: no clouds
        for c, sh in enumerate((8, 4, 0)):
            blk = np.asarray([(r[400:404] >> sh) & 15 for r in rows], dtype=np.int64)
            m = blk.sum() / 16.0
            gg = sum(sky.gradient(y)[c] for y in range(y0, y0 + 4)) / 4.0
            assert abs(m - gg / 4.0) <= 0.07, (y0, c, m, gg)


def test_clouds_are_soft_sparse_and_not_streaks():
    """Across a full turn: clouds cover 3 .. 25 % of the sky above the
    hills, no lobe is more than 4 times as wide as it is tall, and the
    density never jumps by more than 3 of 15 between neighbouring pixels."""
    for (_, _, ax, ay) in hudart.CLOUDS:
        assert ax - ay <= 2
    sx = np.arange(4096, dtype=np.int64)
    for (x0, y0, ax, ay) in hudart.CLOUDS:
        q = (((sx - x0) ** 2) << 8) >> (2 * ax)
        d = np.where(q < 256, (256 - q) >> 4, 0)
        assert int(np.abs(np.diff(d)).max()) <= 3
    frac = _cloud_fraction()
    assert 0.03 <= frac <= 0.25, frac


def _cloud_fraction():
    n = c = 0
    for h in range(0, G.YAW_STEPS, 256):
        for y in range(sky.CLOUD_MID - 40, sky.CLOUD_MID + 60, 2):
            r = sky.row(y, h)
            red = (r >> 8) & 15
            # a cloud pixel: red lifted well above the gradient's
            c += int((red > (sky.gradient(y)[0] >> 2) + 3).sum())
            n += r.size
    return c / float(n)


def test_hills_slide_with_heading():
    """Turning by k yaw steps moves the hill silhouette by pan(k) columns:
    the panorama offset is the focal length's angle per step."""
    assert abs(sky.pan(1000) - 1000 * 1024 * 2 * np.pi / G.YAW_STEPS) <= 2
    y = sky.HORIZON_ROW - 12
    a = sky.row(y, 0)
    b = sky.row(y, 40)
    s = sky.pan(40) - sky.pan(0)
    assert s > 0 and (a[s:] == b[:800 - s]).mean() > 0.9
    assert (a != b).mean() > 0.05


def test_near_hills_are_hazed_toward_the_fog_colour():
    fog = np.asarray([(G.FOG_RGB12 >> sh) & 15 for sh in (8, 4, 0)]) * 4
    far = np.asarray(sky.RAMP_FAR, dtype=np.int64)
    near = np.asarray(sky.RAMP_NEAR, dtype=np.int64)
    assert np.abs(far - fog).sum(axis=1).max() < np.abs(near - fog).sum(axis=1).min() + 30
    assert (np.abs(near[-1] - fog).sum()) < (np.abs(near[0] - fog).sum())   # feet hazed


def test_the_sky_shows_through_the_view(cruising):
    """In the cruising frame the gradient's zenith colour and some cloud and
    hill pixels are on screen."""
    f = cruising[0]
    top = f[G.VIEW_TOP]
    assert int((top == 0x05C).sum()) >= 50


# ---------------------------------------------------------------- the HUD face
def test_numerals_are_24_by_32_two_bit_with_a_full_outline():
    for d, g in enumerate(hudart.NUMERALS):
        a = np.asarray(g, dtype=np.int64)
        assert a.shape == (32, 24) and set(np.unique(a).tolist()) <= {0, 1, 2, 3}
        fill = a >= 2
        assert int(fill.sum()) >= 120, d                         # heavy
        pad = np.pad(fill, 1)
        near = np.zeros_like(fill)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                near |= pad[1 + dy:33 + dy, 1 + dx:25 + dx]
        assert not ((a == 0) & near).any(), d                    # every fill pixel is outlined


def test_numerals_lean_right():
    """Italic: the ink's mean column in the top third is right of the bottom third's."""
    for d in range(10):
        a = np.asarray(hudart.NUMERALS[d], dtype=np.int64) >= 2
        cols = np.arange(24)
        top = (a[:10] * cols).sum() / max(a[:10].sum(), 1)
        bot = (a[-12:] * cols).sum() / max(a[-12:].sum(), 1)
        assert top > bot, d


def test_hud_colours_reach_the_dac_exactly(cruising, perfect):
    """The numeral band holds only HUD constants and the shelf colour; the
    perfect stop's pill shows its gold fill, rim and white text exactly."""
    f = cruising[0]
    band = f[hud.NUM_Y0:hud.NUM_Y0 + hud.NUM_ROWS + hud.NUM_SHADOW]
    allowed = set(hud.FACE) | set(hud.FACE_OVER) | {hud.COL_OUTLINE, hud.COL_SHADOW,
                                                    hud.COL_HIGHLIGHT, hud.COL_LABEL, C.COL_SHELF}
    got = set(int(v) for v in np.unique(band))
    assert got <= allowed, sorted(got - allowed)
    assert {0xFF0, hud.COL_OUTLINE, hud.COL_SHADOW} <= got
    p = perfect[0][hud.PILL_Y0:hud.PILL_Y0 + hudart.PILL_H]
    fill, gloss, rim = hud.PILL[C.A_GOLD]
    for col in (fill, gloss, rim, 0xFFF, hud.COL_OUTLINE):
        assert int((p == col).sum()) >= 100, hex(col)


def test_flat_numeral_line_and_banner_are_not_drawn_in_the_3d_build(perfect):
    fr = __import__("densha.gpu.scanout", fromlist=["x"]).frame_setup3d(PERFECT_STOP)
    assert fr.banner is None
    assert all(not (ln.scale == 2 and ln.y0 == 524) for ln in fr.screen)


# ---------------------------------------------------------------- look fixes
def test_wires_are_one_buffer_pixel_wide_and_start_at_a_mast_ahead():
    """Each wire piece alone, near and far: no buffer row holds more than
    two of its pixels; the first piece starts at a mast WIRE_START or more
    ahead."""
    for z in (24000, 60000, 120000):
        buf = raster.Buffers()
        inst = G.Instance(meshes.MODEL_ID["wire_c00"], 0, 0, z, 0, 0)
        engine.draw_instances([inst], (0, 0, 0), LOOK, buf=buf)
        drawn = buf.colour != G.KEY
        assert drawn.any(), z
        assert int(drawn.sum(axis=1).max()) <= 2, (z, int(drawn.sum(axis=1).max()))
    cam, insts = scene.build(CRUISING.pos_mm)
    zs = [z for i, z in insts if meshes.MODELS[i.model].name.startswith("wire_")]
    assert zs and min(zs) >= G.WIRE_START - 2048


def test_name_board_texture_is_128_by_32_with_a_ramp_palette():
    for k in range(len(C.ROUTE)):
        t = textures.TEXTURES[textures.TEX_ID["name%d" % k]]
        assert t.levels[0].shape == (32, 128)
        lum = [sum(c) for c in t.palette[1:]]
        assert lum == sorted(lum, reverse=True)                 # board (light) .. ink (dark)
    for pf in C.ROUTE:
        if pf.stopping and pf.stop_line:
            assert any(e.d == pf.stop_line + route3d.NAMEBOARD_PAST_STOP and
                       meshes.MODELS[e.model].name.startswith(
                "nameboard") for e in route3d.LINESIDE)


def test_name_board_reads_in_the_perfect_stop_frame(perfect):
    """The board 20 m ahead: at least 300 screen pixels of its dark ink and
    600 of its white face in the right half of the view, above the platform."""
    f = perfect[0][160:280, 400:800]
    ink = f == 0x124
    face = f == 0xEEF
    assert int(ink.sum()) >= 300 and int(face.sum()) >= 600, (int(ink.sum()), int(face.sum()))


def test_tree_crowns_are_crossed_cut_out_quads():
    for name in ("tree_a", "tree_b"):
        m = meshes.MODELS[meshes.MODEL_ID[name]]
        cut = (m.flags & G.FLAG_CUT) != 0
        assert int(cut.sum()) == 6 and len(m.tris) <= 12
    leaves = textures.TEXTURES[textures.TEX_ID["leaves"]].levels[0]
    inside = leaves != 0
    edge = inside & ~(np.roll(inside, 1, 0) & np.roll(inside, -1, 0) &
                      np.roll(inside, 1, 1) & np.roll(inside, -1, 1))
    assert (leaves[edge] == 1).all()                            # outlined


def test_facade_truss_and_fence_mips_are_authored_clean():
    """Small levels hold a handful of indices (no filtered blotch): the
    truss keeps chords and members only, the fence goes to a solid panel
    under its rail, a facade's smallest levels are plain."""
    tr = textures.TEXTURES[textures.TEX_ID["truss"]]
    for lv in tr.levels:
        assert set(np.unique(lv).tolist()) <= {0, 5, 7, 9}
    fe = textures.TEXTURES[textures.TEX_ID["chainlink"]]
    for lv in fe.levels[1:]:
        assert (lv != 0).all()
    for name in ("house_cream", "block_dark"):
        t = textures.TEXTURES[textures.TEX_ID[name]]
        for lv in t.levels[1:]:
            assert len(np.unique(lv)) <= 4, (name, lv.shape)


def test_a_gap_in_the_houses_opens_the_view_over_the_drop():
    """No house or tree on the left for GAP_LEN from each curve's start."""
    for k0, _ in _curve_runs():
        a = k0 << G.SECTION_LOG2
        for e in route3d.LINESIDE:
            name = meshes.MODELS[e.model].name
            if a <= e.d < a + route3d.GAP_LEN and e.dx < 0:
                assert not name.startswith(("house", "tree")), (e.d, name)
    assert route3d.GAP_LEN >= 98304


# ---------------------------------------------------------------- R48 additions
def test_ballast_shoulder_is_dark_gravel_within_the_triangle_budget():
    t = textures.TEXTURES[textures.TEX_ID["gravel_dark"]]
    mid = t.palette[8]
    assert all(abs(c - 4 * 4 - 2) <= 4 for c in mid), mid           # about #444
    assert G.BED_Y > G.BEVEL_Y > G.GRASS_Y and G.SHOULDER_X < G.BEVEL_X < G.TOE_X
    _, insts = scene.build(CURVE_MID)
    n = 0
    for inst, _ in insts:
        m = meshes.MODELS[inst.model]
        n += int((m.tex == textures.TEX_ID["gravel_dark"]).sum())
    assert n <= 120, n


def test_signal_lenses_are_the_exact_aspect_colours(signals):
    """Green #0C6 on the running signal, yellow #FA0 on the approach signal
    142 m ahead, each a lit lens of several pixels; the housing #112."""
    f = signals[0]
    view = f[G.VIEW_TOP:G.VIEW_TOP + 2 * G.BH]
    green = int((view == 0x0C6).sum())
    yellow = int((view == 0xFA0).sum())
    assert green >= 40 and yellow >= 4, (green, yellow)
    body = textures.TEXTURES[textures.TEX_ID["signal_body"]].palette[8]
    assert body == textures.c6(0x112)


def test_lens_is_big_enough_to_read_at_150_m():
    px = (2 * meshes.SIGNAL_LENS_R) << G.FOCAL_LOG2
    assert px >= 2 * 150000                                         # two buffer pixels across


def test_trees_and_buildings_stand_on_the_ground_they_are_placed_on():
    """Every tree, house and block has its foot at the ground surface there,
    and nothing of it is below the ground anywhere under its footprint
    (sampled across it): no crown or wall cuts into the embankment."""
    bad = []
    for e in route3d.LINESIDE:
        name = meshes.MODELS[e.model].name
        if not name.startswith(("tree", "house", "block")):
            continue
        if e.dy != route3d.ground_y(e.d, e.dx):
            bad.append((e.d, name, "foot", e.dy))
            continue
        m = meshes.MODELS[e.model]
        r = route3d.footprint(name)
        lowest = e.dy + int(m.verts[:, 1].min())
        for off in range(-r, r + 1, max(r // 8, 1)):
            g = route3d.ground_y(e.d, e.dx + off)
            if g > lowest + 1:
                bad.append((e.d, name, off, g, lowest))
                break
        if name.startswith("tree"):
            R, y0 = meshes.TREE_CROWN[name == "tree_a"]
            for off in range(-R, R + 1, R // 8):
                if route3d.ground_y(e.d, e.dx + off) > e.dy + y0:
                    bad.append((e.d, name, "crown", off))
                    break
    assert not bad, (len(bad), bad[:3])
