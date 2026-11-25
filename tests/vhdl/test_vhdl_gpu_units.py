"""Stage 1b M1: the engine's arithmetic units and memories against the twin.

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: none.

  gpu_div_rz        units.udiv_vec / rz_of        every z the vertex stage can give
  gpu_div           units.udiv                    the three setup shapes, random + edges
  gpu_trig          tables.SIN / COS (the rot ROM) all 4,096 angles
  depth_code, rec_index + gpu_mem_rec
                    units.depth_code, pixel_reciprocal   every iw of 20 bits
  gpu_mem_*         block form = flat form = the twin's data, every address of
                    every ROM, and the RAMs under random traffic
"""
import os
import random

import numpy as np
import pytest

import gpu1b_vec as V
import nvc_util
from densha.gpu import consts as G
from densha.gpu import tables as T
from densha.gpu import units as U

UNIT_SRC = V.src(*V.GPU_PKGS) + V.src("gpu_e_div.vhd", "gpu_e_div_rz.vhd",
                                      "gpu_e_trig.vhd")


def _run(mode, vec, name, timeout=1200, **gen):
    gen = dict(gen, MODE=mode, VEC=vec)
    out, secs, d = V.simulate(UNIT_SRC + [V.tb("tb_gpu_units.vhd")], "tb_gpu_units", name, gen,
                              timeout=timeout)
    line = V.assert_pass(out, "TB_GPU_UNITS")
    print("{}: {} ({:.1f} s nvc)".format(name, line, secs))
    return line


def _dir(name):
    return nvc_util.build_dir(name)


@pytest.mark.nvc
def test_rz_divider_equals_the_twin_for_every_z():
    d = _dir("gu_rz")
    z = np.arange(G.Z_NEAR, 1 << (G.CAM_Z_BITS - 1), dtype=np.int64)
    q = U.udiv_vec(G.RZ_NUM_LOG2, z)
    p = V.write_vectors(os.path.join(d, "rz.txt"), zip(z, q))
    line = _run("rz", p, "gu_rz")
    assert V.field(line, "n") == len(z)
    # one result a cycle: the pipeline's latency is the twin's charge
    assert V.field(line, "lat") == 21


def _div_vectors(nb, db, qb, n_rand, seed):
    rnd = random.Random(seed)
    rows = []
    for k in range(n_rand):
        d = rnd.randrange(1, 1 << db)
        q = rnd.randrange(0, 1 << qb)
        r = rnd.randrange(0, d)
        n = q * d + r
        if n >= 1 << nb:
            continue
        rows.append((n, d))
    for d in (1, 2, 3, (1 << db) - 1, 1 << (db - 1)):
        for n in (0, 1, d - 1, d, ((1 << qb) - 1) * d + d - 1):
            if 0 <= n < (1 << nb):
                rows.append((n, d))
    out = []
    for n, d in rows:
        q, r = U.udiv(n, d, nb, qb)
        out.append((n, d, q, r))
    return out


SHAPES = {"edge": (2 * G.SCREEN_BITS + 4, 25, G.SCREEN_BITS),
          "area": (G.AREA_REC_NUM_LOG2 + 1, 20, G.AREA_REC_BITS),
          "clip": (G.CAM_Z_BITS + G.CLIP_T_BITS + 1, 20, G.CLIP_T_BITS + 1)}


@pytest.mark.nvc
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_restoring_divider_equals_the_twin(shape):
    nb, db, qb = SHAPES[shape]
    d = _dir("gu_div_" + shape)
    rows = _div_vectors(nb, db, qb, 3000, hash(shape) & 0xFFFF)
    p = V.write_vectors(os.path.join(d, "div.txt"), [(nb, db, qb)] + rows)
    line = _run("div", p, "gu_div_" + shape, NB=nb, DB=db, QB=qb)
    assert V.field(line, "n") == len(rows)
    assert V.field(line, "cyc") == qb + 1          # load, then one quotient bit a cycle


@pytest.mark.nvc
def test_trig_equals_the_rotation_tables_at_every_angle():
    d = _dir("gu_trig")
    p = V.write_vectors(os.path.join(d, "trig.txt"),
                        [(a, T.SIN[a], T.COS[a]) for a in range(G.YAW_STEPS)])
    line = _run("trig", p, "gu_trig")
    assert V.field(line, "n") == G.YAW_STEPS


@pytest.mark.nvc
def test_depth_code_and_reciprocal_equal_the_twin_for_every_iw():
    d = _dir("gu_depth")
    iw = np.arange(1, 1 << G.IW_BITS, dtype=np.int64)
    c0 = U.depth_code(iw, 0)
    c8 = U.depth_code(iw, 8)
    rec, e = U.pixel_reciprocal(iw)
    p = V.write_vectors(os.path.join(d, "depth.txt"), zip(iw, c0, c8, rec, e))
    line = _run("depth", p, "gu_depth")
    assert V.field(line, "n") == len(iw)


# ------------------------------------------------------------------ memories
def _gen():
    import importlib.util
    spec = importlib.util.spec_from_file_location("gen_vhdl_gpu", os.path.join(V.TOOLS,
                                                                                "gen_vhdl_gpu.py"))
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    return g


@pytest.mark.nvc
def test_every_rom_word_in_both_forms_is_the_twins():
    g = _gen()
    d = _dir("gu_mem_rom")
    rows = []
    m30 = (1 << 30) - 1
    roms = [m for m in g.memories() if m[4] == "rom"]
    assert [m[0] for m in roms] == ["texe", "texo", "pal", "mvert", "mtri", "ls", "cl", "sine",
                                    "rec", "hill", "num", "bfont"]   # the TB's instance order
    for k, (name, depth, width, ports, kind, words, mp, _) in enumerate(roms):
        for a, w in enumerate(words):
            a1 = len(words) - 1 - a                  # port 1's own address stream
            w1 = words[a1]
            rows.append((k, a, w & m30, (w >> 30) & m30, w >> 60,
                         a1, w1 & m30, (w1 >> 30) & m30, w1 >> 60))
    # the TB walks every ROM's addresses itself; this file is the expected stream
    p = V.write_vectors(os.path.join(d, "roms.txt"), rows)
    line = _run("roms", p, "gu_mem_rom", timeout=1800)
    assert V.field(line, "n") == len(rows)


@pytest.mark.nvc
def test_ram_forms_agree_under_random_traffic():
    d = _dir("gu_mem_ram")
    p = V.write_vectors(os.path.join(d, "none.txt"), [(0,)])
    line = _run("rams", p, "gu_mem_ram", CYCLES=200000)
    assert V.field(line, "n") >= 140000             # reads compared (re is high 3 cycles in 4)
