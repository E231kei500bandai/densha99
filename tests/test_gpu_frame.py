"""Stage 0b M2, M3: the sim3d frames. Limits, budgets and resources (R40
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
from densha.fixtures import CRUISING, PERFECT_STOP, STATION_STOP, motion_frames
from densha.gpu import consts as G
from densha.gpu import engine, hudart, meshes, route3d, scanout, scene, tables, textures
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
        # a quarter wave of sine (1,025 x 15 bits); cos and the other quadrants by symmetry
        "sin + cos": _ceil((G.YAW_STEPS // 4 + 1) * (G.TRIG_BITS - 1), G.RAMB36_BITS),
        "lineside + sections": _ceil(route3d.rom_bits(), G.RAMB36_BITS),
        "fog": 1,
        "centreline": _ceil(len(tables.CENTRELINE) * (2 * G.WORLD_BITS + G.YAW_LOG2),
                            G.RAMB36_BITS),
        # M4 scanline layers: hill profiles and the numerals share one RAMB36
        # (two RAMB18 halves), the banner font another
        "sky hills + numerals": _ceil(sum(hudart.rom_bits()[:2]), G.RAMB36_BITS),
        "banner font": _ceil(hudart.rom_bits()[2], G.RAMB36_BITS),
    }
    assert hudart.rom_bits()[0] <= G.RAMB36_BITS // 2 and hudart.rom_bits()[1] <= G.RAMB36_BITS // 2
    assert sum(blocks.values()) <= G.ROM_RAMB36_MAX, blocks


def test_trig_rom_is_a_quarter_wave_by_symmetry():
    q = G.YAW_STEPS // 4
    quarter = tables.SIN[:q + 1]
    for a in range(G.YAW_STEPS):
        k, i = a // q, a % q
        v = (quarter[i], quarter[q - i], -quarter[i], -quarter[q - i])[k]
        assert tables.SIN[a] == v and tables.COS[a] == tables.SIN[(a + q) % G.YAW_STEPS]
    assert all(0 <= v < (1 << (G.TRIG_BITS - 1)) for v in quarter)


def test_dsp_count_within_64():
    assert sum(n for _, n in G.DSP_UNITS) <= G.DSP_MAX


# ---------------------------------------------------------------- committed frame, determinism
def _sha_frame(frame):
    return hashlib.sha256(densha_sim.rgb12_text(frame).encode("ascii")).hexdigest()


SIM3D_VIEWS = dict(densha_sim.SIM3D)


@pytest.fixture(scope="module")
def sim3d_frames(cruising):
    out = {"sim3d_cruising": cruising[0]}
    for k in SIM3D_VIEWS:
        if k not in out:
            out[k] = engine.render_view(SIM3D_VIEWS[k])[0]
    return out


@pytest.mark.parametrize("stem", sorted(SIM3D_VIEWS))
def test_committed_sim3d_dump_matches_a_fresh_render(stem, sim3d_frames):
    with open(os.path.join(SHOT_DIR, stem + ".rgb12")) as f:
        want = hashlib.sha256(f.read().encode("ascii")).hexdigest()
    assert _sha_frame(sim3d_frames[stem]) == want, "regenerate with python3 tools/densha_sim.py --3d"


def test_python3_renders_the_same_sim3d_bytes(sim3d_frames):
    code = ("import sys, hashlib; sys.path.insert(0, {t!r}); import densha_sim; "
            "from densha.gpu import engine; "
            "[print(k, hashlib.sha256(densha_sim.rgb12_text(engine.render_view(v)[0]).encode())"
            ".hexdigest()) for k, v in sorted(densha_sim.SIM3D.items())]; "
            "print('py', sys.version_info[:2])"
            ).format(t=os.path.join(ROOT, "tools"))
    try:
        out = subprocess.run(["python3", "-c", code], capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        pytest.skip("no python3 on PATH")
    if out.returncode != 0 and "numpy" in out.stderr:
        pytest.skip("python3 has no numpy")
    assert out.returncode == 0, out.stderr
    lines = out.stdout.strip().splitlines()
    got = dict(l.split(" ", 1) for l in lines[:-1])
    assert sorted(got) == sorted(SIM3D_VIEWS), lines[-1]
    for k in got:
        assert got[k] == _sha_frame(sim3d_frames[k]), (k, lines[-1])


# ---------------------------------------------------------------- scene
def test_ground_covers_the_buffer_below_the_horizon(cruising):
    """The ground ladder and the horizon curtain leave no key below the
    horizon (review fix 4: the haze band no longer shows through)."""
    col = cruising[1].colour
    assert not (col[G.HZB:] == G.KEY).any()


def test_scene_places_nothing_wholly_behind_the_near_plane():
    cam, insts = scene.build(CRUISING.pos_mm)
    for inst, z in insts:
        m = meshes.MODELS[inst.model]
        assert z + m.radius >= G.Z_NEAR
        assert z - m.radius <= min(G.SCENE_Z_FAR, m.zfar)


def test_the_flat_renderer_is_not_touched_by_the_3d_frame(cruising):
    """The visor and the shelf are the flat renderer's rows, except the
    numeral band the HUD face (gpu/hud.py) draws instead of the 4x line."""
    from densha.gpu import hud
    flat = render.render(CRUISING)
    f = cruising[0]
    assert (f[:G.VIEW_TOP] == flat[:G.VIEW_TOP]).all()
    shelf = [y for y in range(G.VIEW_TOP + 2 * G.BH, C.V_ACTIVE)
             if not hud.NUM_Y0 - 2 <= y < hud.NUM_Y0 + hud.NUM_ROWS + hud.NUM_SHADOW]
    diff = [y for y in shelf if not (f[y] == flat[y]).all()]
    assert not diff, diff[:3]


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
    rows = scanout.scene_rows(col, 0, G.LOOK_DEFAULT._replace(smooth="hv"))
    y_even = G.VIEW_TOP + 2 * 50
    assert rows[y_even][300] == 0x444
    assert rows[y_even + 1][300] == 0x666           # (4 + 8) >> 1 with any rounding bit
    assert rows[y_even - 1][300] == 0x666


def test_default_look_is_r44():
    """R44: 4x4 Bayer, eye 1,800 mm, horizontal smoothing."""
    assert G.LOOK_DEFAULT == G.Look("bayer4", 1800, "h")
