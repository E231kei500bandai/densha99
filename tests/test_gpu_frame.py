"""Stage 0b M2: the sim3d frame. Limits, budgets and resources (R40
condition 6), the committed dump, both interpreters (R16), scene build,
wire widths (condition 5) and scan-out smoothing (R41)."""
import hashlib
import os
import subprocess

import numpy as np
import pytest

from conftest import ROOT
from densha import consts as C
from densha import render
from densha.fixtures import CRUISING, motion_frames
from densha.gpu import consts as G
from densha.gpu import engine, meshes, scanout, scene, tables, textures
import densha_sim

SHOT_DIR = os.path.join(ROOT, "docs", "shots")


@pytest.fixture(scope="module")
def cruising():
    return engine.render_view(CRUISING)


def _ceil(a, b):
    return -(-a // b)


# ---------------------------------------------------------------- limits and budget
def _within_limits(cnt, cyc):
    assert cnt["setup"] <= G.MAX_SETUP_TRIS
    assert cnt["rast"] <= G.MAX_RAST_TRIS
    assert cyc <= G.FRAME_CYCLE_BUDGET
    assert cnt["written"] <= cnt["tested"]       # one pixel write per tested pixel at most
    assert cnt["tested"] <= cyc                  # and one tested pixel per cycle


def test_cruising_is_within_every_limit(cruising):
    _, _, cnt, cyc = cruising
    _within_limits(cnt, cyc)


@pytest.mark.slow
@pytest.mark.parametrize("eye_h", G.EYE_H_CHOICES)
def test_motion_frames_are_within_every_limit(eye_h):
    for v in motion_frames(step=8):
        _, _, cnt, cyc = engine.render_view(v, G.LOOK_DEFAULT._replace(eye_h=eye_h))
        _within_limits(cnt, cyc)


def test_cost_model_charges_one_cycle_per_pixel_and_the_full_clear():
    assert G.COST.pixel == 1 and G.COST.clear == 1
    zero = dict((k, 0) for k in ("instances", "vertices", "clipped", "setup", "rast", "rows",
                                 "tested"))
    assert engine.cycles(zero) == G.BW * G.BH + G.COST.vertex_latency
    one = dict(zero, tested=1)
    assert engine.cycles(one) - engine.cycles(zero) == 1


def test_setup_limit_is_enforced():
    insts = [G.Instance(meshes.MODEL_ID["cube"], 0, 0, 9000, 0, 0)] * 200
    with pytest.raises(engine.LimitError):
        engine.draw_instances(insts, (0, 0, 0), G.LOOK_DEFAULT)


# ---------------------------------------------------------------- resources
def test_buffers_take_90_ramb36():
    per = sum(_ceil(G.BUF_PIXELS, depth) for _, depth in G.BUFFER_LANES)
    assert sum(w for w, _ in G.BUFFER_LANES) == 12
    assert G.BW * G.BH == G.BUF_PIXELS
    assert 3 * per == G.BUFFER_RAMB36 <= G.BUFFER_RAMB36_MAX


def test_roms_fit_32_ramb36():
    blocks = {
        "textures": _ceil(textures.rom_bits(), G.RAMB36_BITS),
        "meshes": _ceil(meshes.rom_bits(), G.RAMB36_BITS),
        "pixel reciprocal": _ceil(len(tables.REC_PIX) * G.REC_PIX_BITS, G.RAMB36_BITS),
        "sin + cos": _ceil(2 * len(tables.SIN) * G.TRIG_BITS, G.RAMB36_BITS),
        "fog": 1,
        "centreline": _ceil(len(tables.CENTRELINE) * (2 * G.WORLD_BITS + G.YAW_LOG2),
                            G.RAMB36_BITS),
    }
    assert sum(blocks.values()) <= G.ROM_RAMB36_MAX, blocks


def test_dsp_count_within_64():
    assert sum(n for _, n in G.DSP_UNITS) <= G.DSP_MAX


# ---------------------------------------------------------------- committed frame, determinism
def _sha_frame(frame):
    return hashlib.sha256(densha_sim.rgb12_text(frame).encode("ascii")).hexdigest()


def test_committed_sim3d_dump_matches_a_fresh_render(cruising):
    with open(os.path.join(SHOT_DIR, "sim3d_cruising.rgb12")) as f:
        want = hashlib.sha256(f.read().encode("ascii")).hexdigest()
    assert _sha_frame(cruising[0]) == want, "regenerate with python3 tools/densha_sim.py --3d"


def test_python3_renders_the_same_sim3d_bytes(cruising):
    code = ("import sys, hashlib; sys.path.insert(0, {t!r}); import densha_sim; "
            "from densha.fixtures import CRUISING; from densha.gpu import engine; "
            "f = engine.render_view(CRUISING)[0]; "
            "print(sys.version_info[:2], hashlib.sha256(densha_sim.rgb12_text(f).encode()).hexdigest())"
            ).format(t=os.path.join(ROOT, "tools"))
    try:
        out = subprocess.run(["python3", "-c", code], capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        pytest.skip("no python3 on PATH")
    if out.returncode != 0 and "numpy" in out.stderr:
        pytest.skip("python3 has no numpy")
    assert out.returncode == 0, out.stderr
    other, digest = out.stdout.rsplit(" ", 1)
    assert digest.strip() == _sha_frame(cruising[0]), other


# ---------------------------------------------------------------- scene
def test_ground_covers_the_buffer_below_the_horizon(cruising):
    """The ground ladder leaves no key more than three rows below the
    horizon: rows nearer it look past the last segment (over 330 m) and
    show the scanline haze band."""
    col = cruising[1].colour
    assert not (col[G.HZB + 3:] == G.KEY).any()


def test_scene_places_nothing_wholly_behind_the_near_plane():
    cam, insts = scene.build(CRUISING.pos_mm)
    for inst, z in insts:
        assert z + meshes.MODELS[inst.model].radius >= G.Z_NEAR
        assert z - meshes.MODELS[inst.model].radius <= G.SCENE_Z_FAR


def test_wires_are_at_least_one_pixel_wide():
    """R40 condition 5: each wire piece's width class covers a buffer pixel
    at its far end: width >= z / F."""
    _, insts = scene.build(CRUISING.pos_mm)
    n = 0
    for inst, z in insts:
        name = meshes.MODELS[inst.model].name
        if name.startswith("wire_"):
            wl2 = int(name.rsplit("_", 1)[1])
            far = z + (1 << G.WIRE_PIECE_LOG2)
            assert (1 << wl2) << G.FOCAL_LOG2 >= far or wl2 == G.WIRE_W_LOG2[-1]
            n += 1
    assert n > 0


def test_the_flat_renderer_is_not_touched_by_the_3d_frame(cruising):
    flat = render.render(CRUISING)
    f = cruising[0]
    assert (f[:G.VIEW_TOP] == flat[:G.VIEW_TOP]).all()
    assert (f[G.VIEW_TOP + 2 * G.BH:] == flat[G.VIEW_TOP + 2 * G.BH:]).all()


# ---------------------------------------------------------------- scan-out smoothing
def _row_fixture():
    row = np.full(G.BW, G.KEY, dtype=np.int64)
    row[10] = 0xF00
    row[11] = 0x0F0
    row[12] = 0x0F0
    sky = np.full(C.H_ACTIVE, 0x00E, dtype=np.int64)
    return row, sky


def test_smoothing_off_is_pixel_doubling():
    row, sky = _row_fixture()
    out = scanout._hpass(row, sky, "off", 100)
    assert out[20] == out[21] == 0xF00 and out[22] == out[23] == 0x0F0
    assert out[0] == 0x00E                          # key shows the sky


def test_horizontal_smoothing_means_odd_columns_and_keeps_even():
    row, sky = _row_fixture()
    for y in (100, 101):
        out = scanout._hpass(row, sky, "h", y)
        r = y & 1
        assert out[20] == 0xF00 and out[22] == 0x0F0
        assert out[21] == (((15 + r) >> 1) << 8) | (((15 + r) >> 1) << 4) | 0
        assert out[23] == 0x0F0                     # equal neighbours: unchanged
        # a key neighbour is the sky at that screen position
        assert out[25] == (((15 + r) >> 1) << 4) | ((14 + r) >> 1)
        assert out[17] == 0x00E                     # odd column with key on both sides


def test_vertical_smoothing_means_odd_lines_only():
    col = np.full((G.BH, G.BW), 0x888, dtype=np.int64)
    col[50] = 0x000 + 0x444
    fr = render.frame_setup(CRUISING)
    rows = scanout.scene_rows(col, fr, G.LOOK_DEFAULT._replace(smooth="hv"))
    y_even = G.VIEW_TOP + 2 * 50
    assert rows[y_even][300] == 0x444
    assert rows[y_even + 1][300] == 0x666           # (4 + 8) >> 1 with any rounding bit
    assert rows[y_even - 1][300] == 0x666


def test_default_look_is_bayer4_one_metre_smoothed():
    assert G.LOOK_DEFAULT == G.Look("bayer4", 1024, "h")
