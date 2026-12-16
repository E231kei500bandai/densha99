"""Stage 0b M3: the world. Scenery from the route (R43 art direction brief),
stations, the stop target and its HUD sight, density along the run, the
setup-limit drop policy, solid fog (the horizon curtain went in M5), the mast switch,
the wire stagger, the grass, and the eye-height checks R44 asked for.

Frames are compared by counts and first differences, never by == on a
whole frame (roadmap, Stage 1 item 9)."""
import numpy as np
import pytest

from densha import consts as C
from densha.fixtures import CRUISING, PERFECT_STOP, STATION_STOP
from densha.gpu import consts as G
from densha.gpu import engine, geom, meshes, raster, route3d, scanout, scene, tables, textures
from densha.gpu import units as U

LOOK = G.LOOK_DEFAULT


def _rgb(px):
    return (int(px) >> 8) & 15, (int(px) >> 4) & 15, int(px) & 15


def _buf(pos, eye_h=G.EYE_H_DEFAULT):
    return engine.render_view(CRUISING.replace(pos_mm=pos), LOOK._replace(eye_h=eye_h))


@pytest.fixture(scope="module")
def cruising():
    return engine.render_view(CRUISING)


@pytest.fixture(scope="module")
def perfect():
    return engine.render_view(PERFECT_STOP)


@pytest.fixture(scope="module")
def station():
    return engine.render_view(STATION_STOP)


# ---------------------------------------------------------------- the route
def test_sections_run_outskirts_houses_blocks_station_on_every_leg():
    """Between consecutive platforms the section kinds come in the brief's
    order, each present, none repeated after it ends."""
    order = (G.SEC_OUTSKIRTS, G.SEC_HOUSES, G.SEC_BLOCKS)
    for a, b in zip(C.ROUTE[:-1], C.ROUTE[1:]):
        k0 = (a.end + (1 << G.SECTION_LOG2)) >> G.SECTION_LOG2
        k1 = b.start >> G.SECTION_LOG2
        seq = []
        for k in range(k0, k1):
            s = route3d.SECTIONS[k]
            if s != G.SEC_STATION and (not seq or seq[-1] != s):
                seq.append(s)
        assert tuple(seq) == order, (a.name, b.name, seq)
    for pf in C.ROUTE:
        for d in range(pf.start, pf.end, 4096):
            assert route3d.section_at(d) == G.SEC_STATION


def test_lineside_rom_is_sorted_and_indexed():
    ds = [e.d for e in route3d.LINESIDE]
    assert ds == sorted(ds)
    for k, j in enumerate(route3d.LS_INDEX):
        lo = k << G.SECTION_LOG2
        assert j == len(ds) or ds[j] >= lo
        assert j == 0 or ds[j - 1] < lo


def test_every_section_has_its_scenery():
    """Outskirts: walls and fences; houses: gabled houses, an overpass;
    blocks: multi-storey blocks; a yellow approach signal 600 m before each
    stop line (within half a mast pitch); every platform with face, canopy,
    benches, kiosk and name boards."""
    names = {}
    for e in route3d.LINESIDE:
        names.setdefault(meshes.MODELS[e.model].name, []).append(e)
    by_sec = {}
    for e in route3d.LINESIDE:
        by_sec.setdefault(route3d.section_at(e.d), set()).add(meshes.MODELS[e.model].name)
    assert {"wall", "fence"} <= by_sec[G.SEC_OUTSKIRTS]
    assert {"house_r", "house_b", "overpass", "fence"} <= by_sec[G.SEC_HOUSES]
    assert {"block_s", "block_t"} <= by_sec[G.SEC_BLOCKS]
    for pf in C.ROUTE:
        if pf.stopping and pf.stop_line >= G.APPROACH_SIGNAL:
            want = pf.stop_line - G.APPROACH_SIGNAL
            assert any(abs(e.d - want) <= (1 << (G.TOWER_PITCH_LOG2 - 1)) for e in names["signal_y"])
    for i, pf in enumerate(C.ROUTE):
        on = [meshes.MODELS[e.model].name for e in route3d.LINESIDE if pf.start <= e.d < pf.end + 41000]
        for part in ("platform", "platform_end", "nameboard%d" % i):
            assert part in on, (pf.name, part)
        if pf.end - pf.start > 60000:
            for part in ("canopy", "bench", "kiosk", "destboard"):
                assert part in on, (pf.name, part)


def test_something_passes_the_cab_every_second_at_85_kmh():
    """Along the whole run (origin to the last platform), the gap between
    consecutive things standing within 12 m of the track is never more than
    one second at 85 km/h."""
    mm_per_s = 85 * 1000 * 1000 // 3600                  # 23,611 mm
    ps = [d for d in route3d.passers() if d <= C.ROUTE[-1].end]
    gaps = np.diff(np.asarray(ps, dtype=np.int64))
    worst = int(gaps.max())
    assert worst <= mm_per_s, "gap of {} mm at {}".format(worst, ps[int(gaps.argmax())])


# ---------------------------------------------------------------- the stop target
STATED = {1800: (10, 13)}          # rows the bar moves: 1 m short, 1 m over (eye 1,800 mm)


def _bar_rows_in_buffer(colour):
    """Buffer rows where the stop bar's white middle is at the centre column."""
    col = colour[:, G.CXB]
    white = [y for y in range(G.BH) if _rgb(col[y])[0] >= 14 and _rgb(col[y])[1] >= 14
             and _rgb(col[y])[2] >= 11]
    return white


def test_stop_bar_rows_perfect_short_over_differ_by_the_stated_rows():
    """A perfect stop, a 1 m undershoot and a 1 m overrun put the bar on
    different rows: at 1,800 mm, 10 rows higher for the undershoot and 13
    lower for the overrun (first rows). The rows found in the rendered buffer
    are exactly the ones scene.bar_rows computes."""
    eye = G.EYE_H_DEFAULT
    mark = scene.stop_mark_z(eye)
    line = C.ROUTE[2].stop_line
    got = {}
    for err in (0, -1000, 1000):
        buf = _buf(line + err, eye)[1].colour
        rows = _bar_rows_in_buffer(buf)
        first, end = scene.bar_rows(eye, mark - err)
        assert rows == list(range(first, end)), (err, rows, first, end)
        got[err] = first
    short, over = got[0] - got[-1000], got[1000] - got[0]
    assert (short, over) == STATED[eye]


@pytest.mark.parametrize("eye", G.EYE_H_CHOICES)
def test_stop_bar_stays_in_view_and_moves_at_every_eye_height(eye):
    mark = scene.stop_mark_z(eye)
    p_first, p_end = scene.bar_rows(eye, mark)
    s_first, _ = scene.bar_rows(eye, mark + 1000)
    o_first, o_end = scene.bar_rows(eye, mark - 1000)
    assert o_end <= G.BH - G.STOP_MARGIN_ROWS
    assert p_first - s_first >= 6 and o_first - p_first >= 6
    assert G.HZB < s_first


@pytest.mark.parametrize("eye", G.EYE_H_CHOICES)
def test_sight_holds_the_bar_exactly_within_the_tolerance(eye):
    """The bar is wholly between the arms for every error within +-300 mm,
    touches an arm at +-300, and is outside both at +-600 (R25)."""
    far, near, xl, xr = scene.sight(eye)
    mark = scene.stop_mark_z(eye)
    for err in range(-G.STOP_TOL, G.STOP_TOL + 1, 25):
        first, end = scene.bar_rows(eye, mark - err)
        assert far <= first and end - 1 <= near, err
    assert scene.bar_rows(eye, mark + G.STOP_TOL)[0] == far
    assert scene.bar_rows(eye, mark - G.STOP_TOL)[1] - 1 == near
    assert scene.bar_rows(eye, mark + 600)[0] < far
    assert scene.bar_rows(eye, mark - 600)[1] - 1 > near
    # the brackets stand on the ballast: outside the bar, inside the ballast edge
    rz = U.rz_of(mark)
    bar_l = geom.project(-G.STOP_BAR_X, 0, rz)[0] >> 4
    bal_l = geom.project(-G.SHOULDER_X, 0, rz)[0] >> 4
    assert bal_l < xl < bar_l
    assert abs((xr - G.CXB) - (G.CXB - xl)) <= 1


def test_sight_is_drawn_only_when_the_flat_renderer_would_draw_its_sight(perfect, cruising):
    """From the switch-over (R136) the sight is the HUD's bracket (hud2.sight_shapes)
    on scene.sight's rows and columns, in the modes the flat renderer draws it in."""
    from densha.gpu import hud2
    far, near, xl, xr = scene.sight(G.EYE_H_DEFAULT)
    top = G.VIEW_TOP + 2 * far
    gold = perfect[0][top] == hud2.SIGHT_RGB
    x0, x1 = 2 * xl, 2 * xr + 2
    assert gold[x0 - hud2.SIGHT_W:x0].all() and gold[x1:x1 + hud2.SIGHT_W].all()
    band = cruising[0][top:G.VIEW_TOP + 2 * near + 2, x0 - hud2.SIGHT_W:x0]
    assert not (band == hud2.SIGHT_RGB).any()


def _red(col):
    r = (col >> 8) & 15
    g = (col >> 4) & 15
    return (r >= 12) & (g <= 5)


def test_stop_marker_stands_at_the_line_and_the_bar_in_the_sight(perfect):
    """R151: the chevron board stands at the stop line, so at a perfect stop it is
    beside the cab, out of view (no red pixel), while 8 m out it shows at least 600;
    the bar is between the sight's arms."""
    col = perfect[1].colour
    assert int(_red(col)[:G.HZB].sum()) == 0
    near8 = engine.render_view(PERFECT_STOP.replace(pos_mm=PERFECT_STOP.pos_mm - 8000))[1].colour
    assert int(_red(near8)[:G.HZB].sum()) >= 600
    rows = _bar_rows_in_buffer(col)
    far, near, _, _ = scene.sight(G.EYE_H_DEFAULT)
    assert rows and far <= rows[0] and rows[-1] <= near


# ---------------------------------------------------------------- the eye height (R44)
def _arm_row(z, eye):
    """Buffer row of the top of the cantilever tube at depth z."""
    return G.HZB - (((5650 - eye) * U.rz_of(z)) >> G.PROJ_SHIFT >> G.SUB_BITS)


def test_cantilever_arms_show_on_two_of_the_three_nearest_masts_at_1800():
    """For every camera position over a mast pitch (1 m steps), at least two
    of the three nearest masts ahead have the cantilever tube inside the
    top of the view."""
    eye = G.EYE_H_DEFAULT
    pitch = 1 << G.TOWER_PITCH_LOG2
    for pos in range(500000, 500000 + pitch, 1000):
        d = (pos >> G.TOWER_PITCH_LOG2) << G.TOWER_PITCH_LOG2
        while d - pos < G.Z_NEAR:                    # the nearest mast in front of the near plane
            d += pitch
        zs = [d + k * pitch - pos for k in range(3)]
        shown = sum(1 for z in zs if _arm_row(z, eye) >= 0)
        assert shown >= 2, (pos, zs)


def test_cantilever_is_drawn_on_the_straight():
    """The second mast's tube is in the buffer at its projected row, across
    the columns between the mast and the track (a straight stretch)."""
    pos = 300000
    cruising = _buf(pos)
    pitch = 1 << G.TOWER_PITCH_LOG2
    z = ((((pos >> G.TOWER_PITCH_LOG2) + 2) << G.TOWER_PITCH_LOG2)) - pos
    rz = U.rz_of(z)
    y = (G.HZB << 4) - (((5600 - G.EYE_H_DEFAULT) * rz) >> G.PROJ_SHIFT)
    row = y >> 4
    x0 = (geom.project(G.TOWER_X + 400, 0, rz)[0] >> 4)
    x1 = (geom.project(-200, 0, rz)[0] >> 4)
    seg = cruising[1].colour[row - 1:row + 2, x0:x1]
    drawn = (seg != G.KEY).any(axis=0)
    assert pitch and drawn.mean() >= 0.9, (row, x0, x1, drawn.tolist())


# ---------------------------------------------------------------- limits
def _tris(insts):
    return sum(len(meshes.MODELS[i.model].tris) for i, _ in insts)


def test_drop_policy_drops_the_farthest_and_never_the_ground():
    """The safety net (M5: a linear scan; it never fires on the route): over
    the limit, whole unprotected instances go farthest first."""
    g = meshes.MODEL_ID["ground0f"]
    h = meshes.MODEL_ID["house_r"]
    ng, nh = len(meshes.MODELS[g].tris), len(meshes.MODELS[h].tris)
    out = [(G.Instance(g, 0, 0, 500000 + 16384 * k, 0, 0), 16384 * k, True, ng) for k in range(40)]
    out += [(G.Instance(h, 9000, 0, 500000 + 2000 * k, 0, 0), 2000 * k, False, nh)
            for k in range(80)]
    kept = scene.drop_to_limit(out)
    assert sum(e[3] for e in kept) <= G.MAX_SETUP_TRIS
    assert sum(1 for e in kept if e[2]) == 40                     # every ground segment kept
    kz = [e[1] for e in kept if not e[2]]
    dz = [e[1] for e in out if not e[2] and e not in kept]
    assert dz and kz and max(kz) < min(dz)                        # whole instances, farthest first


def test_raster_limit_is_enforced(monkeypatch):
    cam, insts = scene.build(CRUISING.pos_mm)
    monkeypatch.setattr(G, "MAX_RAST_TRIS", 100)
    with pytest.raises(engine.LimitError):
        engine.draw_instances([i for i, _ in insts], cam, LOOK)


@pytest.mark.parametrize("pos", [0, 200000, 671744 - 120000, 1250000, 2392000, 2400000, 4790000])
def test_scene_build_stays_inside_the_setup_limit(pos):
    cnt = raster.new_counters()
    _, insts = scene.build(pos, G.EYE_H_DEFAULT, cnt)
    assert cnt["drops"] == 0 and _tris(insts) <= G.MAX_SETUP_TRIS


SWEEP_STEP = 4096


def _sweep_one(pos):
    from test_gpu_m5 import ground_holes
    cnt = raster.new_counters()
    cam, insts = scene.build(pos, G.EYE_H_DEFAULT, cnt)
    buf, cnt = engine.draw_instances([i for i, _ in insts], cam, LOOK, cnt=cnt)
    cyc = engine.cycles(cnt)
    return (pos, cnt["setup"], cnt["rast"], cyc, cnt["written"] <= cnt["tested"],
            len(ground_holes(buf.colour)), cnt["drops"])


@pytest.mark.slow
def test_every_frame_along_the_run_is_inside_every_limit():
    """Every 4 m (M5; the review found the worst frame off the 16 m grid)
    from 2 m to past the last platform, through every curve, at 1,800 mm:
    1,536 set up, 1,024 rasterised, 600,000 cycles, one write per tested
    pixel, no drop, no hole in the ground with the curtain gone (the guard
    band holds: no register overflows, or the render raises); and the
    frame sequencing (§7b) never shows a buffer twice."""
    import multiprocessing
    ps = list(range(2048, C.ROUTE[-1].end + 98304, SWEEP_STEP))
    with multiprocessing.get_context("fork").Pool(4) as pool:
        res = pool.map(_sweep_one, ps, chunksize=4)
    bad = [r for r in res if r[1] > G.MAX_SETUP_TRIS or r[2] > G.MAX_RAST_TRIS or
           r[3] > G.FRAME_CYCLE_BUDGET or not r[4] or r[5] or r[6]]
    assert not bad, (len(bad), bad[0])
    curved = [r for r in res if route3d.CURVED[r[0] >> G.SECTION_LOG2]]
    assert len(curved) >= 120                          # the curves were swept
    shown = engine.swap_sequence([r[3] for r in res])
    assert engine.repeats(shown) == []
    assert max(r[3] for r in res) > 400000              # the sweep did draw full scenes


# ---------------------------------------------------------------- horizon and fog
@pytest.mark.parametrize("which", ["cruising", "station", "perfect"])
def test_no_hole_below_the_horizon_without_a_curtain(which, request):
    from test_gpu_m5 import ground_holes
    assert ground_holes(request.getfixturevalue(which)[1].colour) == []


@pytest.mark.parametrize("which", ["cruising", "station"])
def test_solid_fog_is_the_fog_colour_exactly(which, request):
    """R43: at maximum depth the fog colour is written as is, no dither:
    every pixel whose stored depth is in a solid-fog bucket is 0x8AB (and a
    key pixel shows the sky layer, which is 0x8AB below the horizon row)."""
    buf = request.getfixturevalue(which)[1]
    solid = np.asarray(tables.FOG, dtype=np.int64)[buf.depth >> G.FOG_INDEX_SHIFT] == G.FOG_SOLID
    solid &= buf.depth > 0
    assert int(solid.sum()) >= 1            # M5: few without the curtain (13 in cruising)
    bad = solid & (buf.colour != G.FOG_RGB12)
    assert not bad.any(), np.argwhere(bad)[0]
    assert G.HAZE == textures.c6(G.FOG_RGB12)


def test_fog_table_is_clear_near_monotone_and_solid_from_the_far_depth():
    f = tables.FOG
    assert all(a >= b for a, b in zip(f, f[1:]))             # index up = nearer = less fog
    assert tables.fog_of_z(G.FOG_START) == 0
    assert tables.fog_of_z(G.FOG_SOLID_Z) == G.FOG_SOLID
    assert tables.fog_of_z(G.FOG_SOLID_Z - 1) < G.FOG_SOLID
    assert G.SCENE_Z_FAR == G.FOG_SOLID_Z
    code = U.depth_code(np.asarray([U.rz_of(G.SCENE_Z_FAR)], dtype=np.int64), 0)
    assert tables.FOG[int(code[0]) >> G.FOG_INDEX_SHIFT] == G.FOG_SOLID


# ---------------------------------------------------------------- the mast switch (review fix 1)
def _tower_alone(name, z):
    buf = raster.Buffers()
    inst = G.Instance(meshes.MODEL_ID[name], G.TOWER_X, 0, z, 0, 0)
    engine.draw_instances([inst], (0, 0, 0), LOOK, buf=buf)
    return buf.colour


def test_mast_does_not_pop_at_the_switch_distance():
    """At TOWER_NEAR the lattice model and the far model cover the same
    pixels to within 3 % and their mean colours agree within one 4-bit step."""
    for st in ("p", "m"):
        a = _tower_alone("tower_near_" + st, G.TOWER_NEAR)
        b = _tower_alone("tower_far_" + st, G.TOWER_NEAR)
        ma, mb = a != G.KEY, b != G.KEY
        diff = int((ma ^ mb).sum())
        assert diff <= 0.03 * int(ma.sum()), (diff, int(ma.sum()))
        for sh in (8, 4, 0):
            ca = ((a[ma] >> sh) & 15).mean()
            cb = ((b[mb] >> sh) & 15).mean()
            assert abs(ca - cb) <= 1.0


def test_lattice_mips_go_solid_in_the_far_masts_colour():
    lat = textures.TEXTURES[textures.TEX_ID["lattice"]]
    for lv in lat.levels[2:]:
        assert (lv != 0).all() and len(set(lv.reshape(-1).tolist())) == 1


# ---------------------------------------------------------------- wires (review fix 3)
def test_contact_wire_is_staggered_and_the_messenger_is_above_it():
    for par in (0, 1):
        s0 = G.STAGGER if par == 0 else -G.STAGGER
        xs = []
        for k in range(4):
            c = meshes.MODELS[meshes.MODEL_ID["wire_c{}{}".format(par, k)]]
            m = meshes.MODELS[meshes.MODEL_ID["wire_m{}{}".format(par, k)]]
            cx = c.verts[0, 0]
            assert abs(cx - m.verts[0, 0]) <= 1 and m.verts[0, 1] > c.verts[0, 1]
            xs.append(cx)
        assert abs(xs[0] - s0) <= 1 and abs(xs[2]) <= 1        # +S at the mast, 0 mid-span
    for st, sgn in (("p", 1), ("m", -1)):
        t = meshes.MODELS[meshes.MODEL_ID["tower_near_" + st]]
        low = t.verts[t.verts[:, 1] == G.WIRE_Y]
        arm = (low[:, 0].min() + low[:, 0].max()) / 2.0 + G.TOWER_X
        assert abs(arm - sgn * G.STAGGER) <= 1


def test_wire_pieces_are_screen_space_lines():
    """Every wire triangle is a FLAG_LINE triangle over a 4-vertex group
    whose offsets are -1, +1, +1, -1."""
    for m in meshes.MODELS:
        if m.name.startswith("wire_"):
            assert ((m.flags & G.FLAG_LINE) != 0).all()
            sd = m.sdx.reshape(-1, 4)
            assert (sd == np.asarray([-1, 1, 1, -1])).all()


# ---------------------------------------------------------------- grass (review fix 2)
def test_grass_is_muted_and_varies_in_patches_metres_across():
    gr = textures.TEXTURES[textures.TEX_ID["grass"]]
    pal = np.asarray(gr.palette[1:], dtype=np.int64)
    sat = pal[:, 1] - np.maximum(pal[:, 0], pal[:, 2])
    assert sat.max() <= 26                         # no greener than #4A3 (6-bit 18, 42, 14)
    idx = gr.levels[0].astype(np.int64)            # 64 mm texels; 1 m boxes of 16 x 16
    boxes = idx.reshape(8, 16, 8, 16).mean(axis=(1, 3))
    assert boxes.max() - boxes.min() >= 3.0        # value differs from patch to patch
    assert sum(1 for row in G.PATCH_DARK if any(row)) == G.GRASS_VARIANTS


def test_grass_variant_is_a_pure_function_of_the_segment():
    vs = [scene.grass_var(d, 14) for d in range(0, 1 << 22, 1 << 14)]
    assert set(vs) == {0, 1, 2, 3}
