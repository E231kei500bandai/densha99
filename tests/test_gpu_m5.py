"""Stage 0b M5: the blind review's fix round (ruling R54).

ROMs counted by block shape, the engine's colour clear and persistent
buffers, the drop rule as a hardware safety net that never fires on the
route, ground without cracks (and no horizon curtain), the row-start rule,
the depth ratio, widths, the latched sky heading, wire caps, and the look
items (fence, name board, banners).

Frames are compared with np.array_equal or by counts, never by == on a whole
frame."""
import random

import numpy as np
import pytest

from densha import consts as C
from densha.fixtures import CRUISING, PERFECT_STOP, STATION_STOP
from densha.gpu import consts as G
from densha.gpu import engine, geom, hud, meshes, raster, resources, route3d, scanout, scene
from densha.gpu import tables, textures
from densha import hw

LOOK = G.LOOK_DEFAULT
CURVE_MID = 557056


def ground_holes(colour):
    """Key pixels where the ground must be: every row from HZB + 12 down
    (nearer than the ground's far end at any eye height and section), and
    isolated keys (all four neighbours drawn) in rows HZB + 8 .. HZB + 11.
    Key pixels nearer the horizon are beyond the far end of the ground,
    where the sky layer shows the fog colour exactly, as solid fog would."""
    k = colour == G.KEY
    full = [(int(a) + G.HZB + 12, int(b)) for a, b in np.argwhere(k[G.HZB + 12:])]
    iso = []
    for a, b in np.argwhere(k[G.HZB + 8:G.HZB + 12]):
        r = int(a) + G.HZB + 8
        nb = ((r - 1, b), (r + 1, b), (r, b - 1), (r, b + 1))
        if all(0 <= y < G.BH and 0 <= x < G.BW and not k[y, x] for y, x in nb):
            iso.append((r, int(b)))
    return full + iso


def _owners(pos, eye_h=G.EYE_H_DEFAULT):
    """The buffer and, per pixel, the name of the model that wrote it last."""
    cam, insts = scene.build(pos, eye_h)
    buf = raster.Buffers()
    owner = np.full((G.BH, G.BW), "", dtype=object)
    for inst, _ in insts:
        before = buf.colour.copy()
        bd = buf.depth.copy()
        engine.draw_instances([inst], cam, LOOK._replace(eye_h=eye_h), buf=buf)
        owner[(buf.depth != bd) | (buf.colour != before)] = meshes.MODELS[inst.model].name
    return buf, owner


# ---------------------------------------------------------------- A1: ROMs by block shape
def test_lane_mapping_counts_blocks_by_shape():
    assert resources.lanes(1024, 36)[0] == 2                     # one RAMB36 1K x 36
    assert resources.lanes(1025, 36)[0] == 3                     # one word over: one more half
    assert resources.lanes(512, 72)[0] == 2 and resources.lanes(512, 72, ports=2)[0] == 4
    assert resources.lanes(54122, 4, ports=2)[0] == 14           # 7 RAMB36 8K x 4
    # the buffers' own mapping: 9 + 2 + 1 bit lanes fit the 30 RAMB36 §7b states
    assert resources.lanes(G.BUF_PIXELS, 12, ports=2)[0] <= 2 * G.BUFFER_RAMB36 // 3


def test_roms_fit_their_ramb36_by_shape():
    """The ROMs and tables, the Stage 5c HUD's in place of the Stage 1b face's
    (R136), within ROM_RAMB36_MAX, and with the buffers within the design's 126."""
    rows, total = resources.table()
    names = [r[0] for r in rows]
    for want in ("texels, even rows", "texels, odd rows", "palettes", "mesh vertices",
                 "mesh triangles", "lineside", "centreline", "sine", "pixel reciprocal",
                 "sky hill profiles", "HUD face H", "HUD face Z", "HUD gauge ticks", "HUD sine",
                 "instance list (RAM)"):
        assert want in names
    assert "HUD numerals" not in names and "banner font" not in names
    assert total <= G.ROM_RAMB36_MAX, rows
    assert total + G.BUFFER_RAMB36 <= G.DESIGN_RAMB36_MAX
    lut = [r[0] for r in rows if r[5] == "LUT"]
    assert "fog" in lut and "model records" in lut


def test_bilinear_reads_four_texels_from_two_banks():
    """Rows v and v + 1 of any level are in different banks (by row parity),
    except a one-row level, which both banks hold: two ports a bank read the
    four taps in one cycle."""
    for t in textures.TEXTURES:
        for lv in t.levels:
            h = lv.shape[0]
            for v in range(h):
                v1 = (v + 1) & (h - 1)
                assert h == 1 or (v & 1) != (v1 & 1)


def test_tables_are_cut_to_the_route():
    assert len(route3d.LINESIDE) <= 1024
    assert G.LINESIDE_BITS == 72
    assert tables.CL_REACH >= tables.POS_MAX + tables.SCENE_REACH
    assert len(tables.CENTRELINE) <= 1024
    assert max(e.d for e in route3d.LINESIDE) < tables.POS_MAX + G.SCENE_Z_FAR + 1
    assert C.ROUTE[-1].stop_line + 3000 < tables.POS_MAX            # the game ends before it


# ---------------------------------------------------------------- A2: clear and swap
def test_a_repeated_frame_shows_the_same_picture():
    """A slow job: the front buffer is shown again, pixel for pixel (scan-out
    never writes), and it is a whole picture, not an empty one."""
    f = G.FRAME_CYCLES
    views = [CRUISING.replace(pos_mm=500000 + 2000 * k) for k in range(4)]
    from densha.gpu import hud2
    st = hud2.settle(views[0])                     # the HUD held: the picture alone repeats
    out = engine.run_frames(views, cycles_override=[100, f + 5000, 100, 100], hud=[st] * 5)
    assert len(out) == 4
    assert np.array_equal(out[0], out[1])                       # tick 2 repeats tick 1
    assert not np.array_equal(out[1], out[2])                   # then the late view arrives
    view = out[1][G.VIEW_TOP + 2 * G.HZB:G.VIEW_BOT + 1]
    assert int((view == tables_fog()).sum()) < view.size // 4   # ground, not empty fog


def tables_fog():
    return G.FOG_RGB12


def test_clear_empties_colour_and_depth():
    b = raster.Buffers()
    b.colour[3, 4] = 0x123
    b.depth[3, 4] = 77
    b.clear()
    assert int((b.colour != G.KEY).sum()) == 0 and int(b.depth.sum()) == 0


def test_sky_pans_by_the_buffer_heading_not_the_current_view():
    a = CRUISING.replace(pos_mm=CURVE_MID)
    b = CRUISING.replace(pos_mm=CURVE_MID + 60000)
    pa = engine.FramePair()
    pa.draw(a)
    pa.swap()
    buf = pa.bufs[pa.front]
    assert buf.heading == geom.pose(a.pos_mm)[2] != geom.pose(b.pos_mm)[2]
    fa = scanout.compose(buf, a, LOOK)
    fb = scanout.compose(buf, b, LOOK)
    band = slice(140, 240)                                       # view rows above the horizon
    assert np.array_equal(fa[band], fb[band])
    buf.heading = geom.pose(b.pos_mm)[2]
    fc = scanout.compose(buf, a, LOOK)
    assert not np.array_equal(fa[band], fc[band])


# ---------------------------------------------------------------- A3: the drop rule
def _old_drop(out, limit):
    total = sum(e[3] for e in out)
    order = sorted((k for k in range(len(out)) if not out[k][2]), key=lambda k: -out[k][1])
    drop = set()
    for k in order:
        if total <= limit:
            break
        drop.add(k)
        total -= out[k][3]
    return [o for k, o in enumerate(out) if k not in drop]


def test_drop_scan_equals_the_stable_sort_including_ties():
    rng = random.Random(5)
    for trial in range(300):
        n = rng.randint(1, 60)
        out = [(trial * 1000 + k, rng.choice((-3000, 0, 5000, 5000, 9000, rng.randint(0, 99999))),
                rng.random() < 0.3, rng.randint(1, 60)) for k in range(n)]
        limit = rng.randint(sum(e[3] for e in out if e[2]), sum(e[3] for e in out) + 5)
        st = {}
        got = scene.drop_to_limit(out, limit, stats=st)
        assert got == _old_drop(out, limit), trial
        assert st["scanned"] == st["dropped"] * n


def test_drop_rule_never_drops_the_protected():
    out = [(k, 100 * k, True, 50) for k in range(10)] + [(99, 1, False, 50)]
    with pytest.raises(hw.WidthError):
        scene.drop_to_limit(out, 400)


def test_drop_rule_never_fires_on_the_route():
    """A 4 m sweep of the scene build: the triangle bound (clipping counted)
    stays inside 1,536 everywhere, the list inside its RAM."""
    worst = (0, 0)
    for p in range(2048, tables.POS_MAX, 4096):
        cnt = raster.new_counters()
        scene.build(p, G.EYE_H_DEFAULT, cnt)
        assert cnt["drops"] == 0, p
        assert cnt["list"] <= G.LIST_ENTRIES
        worst = max(worst, (cnt["list"], p))
    assert worst[0] >= 60


def _segment_tris(name):
    return len(meshes.MODELS[meshes.MODEL_ID[name]].tris)


def test_protected_instances_alone_fit_at_every_position():
    """An upper bound over every camera position in each 16 m window: every
    ground segment, cap and sleeper group any position in the window can
    emit, each doubled if any of them can reach the near plane. It stays
    inside 1,536, so the drop rule always ends and engine.LimitError cannot
    fire."""
    l0, l1 = G.LADDER
    slack = 4096                                     # the curve turns a far corner nearer
    worst = 0
    for p in range(0, tables.POS_MAX + 1, 1 << 14):
        q = p + (1 << 14) - 1
        tot = 0
        for lvl, (lg, z0, z1) in enumerate(G.LADDER):
            nxt = G.LADDER[lvl + 1][0] if lvl + 1 < len(G.LADDER) else lg
            lo = ((p + l0[1]) >> l0[0]) << l0[0] if lvl == 0 else ((p + l0[2]) >> l1[0]) << l1[0]
            hi = ((q + z1) >> nxt) << nxt
            L = (1 << lg) + G.GROUND_OVERLAP[lvl]
            d = lo
            while d < hi:
                sec = route3d.SECTIONS[d >> G.SECTION_LOG2]
                emb = sec == G.SEC_HOUSES
                arc = "a" if route3d.CURVED[d >> G.SECTION_LOG2] else ""
                n = _segment_tris("ground{}{}{}".format(lvl, "e" if emb else "f", arc))
                if not emb and d >= (1 << 16) and route3d.SECTIONS[(d - 1) >> 16] == G.SEC_HOUSES:
                    n += _segment_tris("ground_cap")
                near = d - slack <= q + G.Z_NEAR and d + L + slack >= p + G.Z_NEAR
                tot += 2 * n if near else n
                d += 1 << lg
        g = G.SLEEPER_GROUP_LOG2
        d = ((p - (1 << g)) >> g) << g
        while d < q + G.SLEEPER_END:
            near = d - slack <= q + G.Z_NEAR and d + (1 << g) + slack >= p + G.Z_NEAR
            tot += (2 if near else 1) * _segment_tris("sleepers")
            d += 1 << g
        worst = max(worst, tot)
    assert worst <= G.MAX_SETUP_TRIS, worst


def test_triangle_bound_covers_clipping():
    """Every instance of the cruising and curve frames sets up no more
    triangles than its bound."""
    for pos in (CRUISING.pos_mm, CURVE_MID, PERFECT_STOP.pos_mm):
        cam = geom.pose(pos)
        cap = {}
        orig = scene.drop_to_limit

        def keep(out, limit=G.MAX_SETUP_TRIS, stats=None):
            cap["out"] = list(out)
            return orig(out, limit, stats)
        scene.drop_to_limit = keep
        try:
            scene.build(pos)
        finally:
            scene.drop_to_limit = orig
        for inst, z, prot, bound in cap["out"]:
            cnt = raster.new_counters()
            engine.draw_instances([inst], cam, LOOK, cnt=cnt)
            assert cnt["setup"] <= bound, (meshes.MODELS[inst.model].name, cnt["setup"], bound)


# ---------------------------------------------------------------- A4: cracks
def test_the_horizon_curtain_is_gone():
    assert "curtain" not in meshes.MODEL_ID and "curtain" not in textures.TEX_ID


def test_near_clip_makes_the_same_point_from_both_triangles_of_an_edge():
    a = (-5000, -1800, 900, 0, 0)
    b = (4000, -1800, 7000, 512, 300)
    c1 = (3000, 500, 9000, 100, 100)
    c2 = (-4000, 900, 600, 50, 400)
    t1, _ = geom.clip_near([a, b, c1])
    t2, _ = geom.clip_near([b, a, c2])
    p1 = set(v for t in t1 for v in t if v[2] == G.Z_NEAR)
    p2 = set(v for t in t2 for v in t if v[2] == G.Z_NEAR)
    assert p1 & p2                                  # the point on edge a-b is shared exactly


@pytest.mark.parametrize("which", [CRUISING, STATION_STOP, PERFECT_STOP,
                                   CRUISING.replace(pos_mm=CURVE_MID)])
def test_no_hole_in_the_ground_of_the_reference_frames(which):
    _, buf, _, _ = engine.render_view(which)
    assert ground_holes(buf.colour) == []


@pytest.mark.slow
@pytest.mark.parametrize("base", [3440640, 2850816])
def test_no_hole_in_the_ground_every_metre_where_the_review_found_them(base):
    """1 m steps over 64 m at the two places the review found one-pixel
    holes (ground0f meets ground1f on the bevel; the houses section)."""
    import multiprocessing
    ps = list(range(base, base + 65536, 1024))
    with multiprocessing.get_context("fork").Pool(4) as pool:
        res = pool.map(_holes_at, ps, chunksize=4)
    bad = [r for r in res if r[1]]
    assert not bad, bad[:3]


def _holes_at(pos):
    cam, insts = scene.build(pos)
    buf, _ = engine.draw_instances([i for i, _ in insts], cam, LOOK)
    return pos, ground_holes(buf.colour)


# ---------------------------------------------------------------- B: cost model
def test_row_start_walk_equals_the_closed_form():
    """Every row of every triangle of the reference frames: the edge walk
    (carries, the middle-vertex reload, the column-0 walker) gives the
    closed-form accumulators exactly."""
    orig = raster.draw
    seen = {"rows": 0, "clipped": 0}

    def draw(st, buf, look, cnt):
        rs = raster.row_starts(st)
        if rs is not None:
            py, xs, acc = rs
            pa = np.asarray(py, dtype=np.int64)
            xa = np.asarray(xs, dtype=np.int64)
            cx = (xa << G.SUB_BITS) + (G.SUB >> 1) - st.x0
            cy = (pa << G.SUB_BITS) + (G.SUB >> 1) - st.y0
            for k, a0 in enumerate((st.iw0, st.uw0, st.vw0)):
                gx, gy = st.grad[k]
                assert np.array_equal((a0 << G.GRAD_FRAC) + gx * cx + gy * cy,
                                      np.asarray(acc[k], dtype=np.int64))
            seen["rows"] += len(py)
            seen["clipped"] += int((xa == 0).sum())
        return orig(st, buf, look, cnt)
    raster.draw = draw
    try:
        for v in (CRUISING, PERFECT_STOP, CRUISING.replace(pos_mm=CURVE_MID)):
            engine.render_view(v)
    finally:
        raster.draw = orig
    assert seen["rows"] > 10000 and seen["clipped"] > 100


def test_setup_cost_is_the_schedule():
    assert G.COST.setup == G.SETUP_SCHEDULE_CYCLES == 52
    assert G.COST.setup_reject < G.COST.setup
    # a restoring divider with a q-bit quotient takes q cycles; the slowest of the seven
    # (area reciprocal, 22 bits) starts at cycle 6 and ends by cycle 28
    assert 6 + G.AREA_REC_BITS <= 28 and 6 + G.SCREEN_BITS <= 28


def test_dsp_list_is_inside_64():
    total = sum(n for _, n in G.DSP_UNITS)
    assert total <= G.DSP_MAX
    names = " ".join(n for n, _ in G.DSP_UNITS)
    assert "row starts" in names and "projection" in names and "row squares" in names


def test_depth_ratio_over_32_is_refused():
    tex = textures.TEXTURES[textures.TEX_ID["concrete"]]
    ok = ((100, 100, 1 << 14, 0, 0), (900, 100, 1 << 14, 64, 0), (100, 900, 1 << 9, 0, 64))
    raster.setup(ok, tex, 15, 0)
    bad = ((100, 100, 1 << 15, 0, 0), (900, 100, 1 << 15, 64, 0), (100, 900, (1 << 10) - 1, 0, 64))
    with pytest.raises(hw.WidthError):
        raster.setup(bad, tex, 15, 0)


def test_list_and_vertex_widths_are_checked():
    with pytest.raises(hw.WidthError):
        geom.list_entry((1 << 19, 0, 5000, 0))
    with pytest.raises(hw.WidthError):
        geom.list_entry((0, 0, 1 << 19, 0))
    geom.list_entry(((1 << 19) - 1, 0, (1 << 19) - 1, 0))


# ---------------------------------------------------------------- B11: wires
def _components(mask):
    seen = np.zeros(mask.shape, dtype=bool)
    n = 0
    for r, c in np.argwhere(mask):
        if seen[r, c]:
            continue
        n += 1
        st = [(r, c)]
        seen[r, c] = True
        while st:
            y, x = st.pop()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < mask.shape[0] and 0 <= xx < mask.shape[1] and \
                            mask[yy, xx] and not seen[yy, xx]:
                        seen[yy, xx] = True
                        st.append((yy, xx))
    return n


@pytest.mark.parametrize("pos", [CURVE_MID, 540000, 580000, 2000000])
def test_contact_wire_has_no_gap_where_its_line_axis_flips(pos):
    cam, insts = scene.build(pos)
    ws = [i for i, _ in insts if meshes.MODELS[i.model].name.startswith("wire_c")]
    buf, _ = engine.draw_instances(ws, cam, LOOK)
    assert _components(buf.colour != G.KEY) == 1


# ---------------------------------------------------------------- C: look
def test_fence_mesh_leaves_three_quarters_open():
    lv = textures.TEXTURES[textures.TEX_ID["chainlink"]].levels[0]
    body = lv[2:]                                    # under the top rail
    assert int((body != 0).sum()) * 4 <= body.size


def test_name_board_reads_whole_at_the_perfect_stop():
    """The board's face drawn alone, eroded by a pixel: in the full frame
    every one of those pixels is the board's, so nothing stands in front of
    it (the marker post is clear of it) and its edge is clean (the platform's
    rear fence no longer crosses its end)."""
    k = [i for i, pf in enumerate(C.ROUTE) if pf.stop_line and pf.stopping and
         abs(pf.stop_line - PERFECT_STOP.pos_mm) < 1000][0]
    name = "nameboard%d" % k
    cam, insts = scene.build(PERFECT_STOP.pos_mm)
    board = [i for i, _ in insts if meshes.MODELS[i.model].name == name]
    assert len(board) == 1
    alone, _ = engine.draw_instances(board, cam, LOOK)
    m = alone.colour != G.KEY
    core = m.copy()
    core[1:] &= m[:-1]
    core[:-1] &= m[1:]
    core[:, 1:] &= m[:, :-1]
    core[:, :-1] &= m[:, 1:]
    assert int(core.sum()) > 600
    _, owner = _owners(PERFECT_STOP.pos_mm)
    others = set(owner[core].tolist()) - {name}
    assert others == set(), others


@pytest.mark.parametrize("which", [PERFECT_STOP, STATION_STOP])
def test_banner_covers_neither_the_marker_nor_the_sight_nor_the_bar(which):
    fr = scanout.frame_setup3d(which)
    assert hud.banner_text(fr) is not None
    buf, owner = _owners(which.pos_mm)
    keep = np.isin(owner, ["stopmarker", "stopbar"])
    marks = scanout.sight_masks(LOOK.eye_h) if fr.sight else {}
    hits = 0
    pill_px = 0
    for y in range(hud.PILL_Y0, hud.PILL_Y0 + hud.A.PILL_H):
        probe = np.full(C.H_ACTIVE, -1, dtype=np.int64)
        on = hud._pill(y, fr, probe) != -1
        pill_px += int(on.sum())
        if G.VIEW_TOP <= y <= G.VIEW_BOT:
            row = keep[(y - G.VIEW_TOP) >> 1][np.arange(C.H_ACTIVE) >> 1]
            hits += int((on & row).sum())
        if y in marks:
            g, e = marks[y]
            hits += int((on & (g | e)).sum())
    assert pill_px > 5000 and hits == 0
