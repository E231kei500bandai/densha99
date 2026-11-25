"""Stage 1b M4: gpu_engine's whole job for the four frames' pos_mm (clear, scene
build, drop, draw into gpu_fb's back buffer): the buffers equal the twin's, every
phase's cycles equal engine.phases, the job's cycles equal engine.cycles (no cycle
uncharged or charged twice), and the heading is the camera's. Also one job with
the triangle limit lowered so the drop rule fires.

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: tests/vhdl/test_vhdl_gpu_draw.py.

    pytest tests/vhdl/test_vhdl_gpu_engine.py      (~2 min)
"""
import pytest

import gpu1b_vec as V
from densha.gpu import consts as G
from densha.gpu import engine as E


def check(name, pos, look=G.LOOK_DEFAULT, limit=None, empty=False):
    buf, cnt, heading = V.record_job(pos, look, limit, empty)
    line, col, dep, secs = V.replay_job(name, pos, look, limit, empty=empty)
    nc, nd, first = V.compare_buffers(col, dep, buf)
    ph = E.phases(cnt)
    got = {k: V.field(line, k) for k in V.ENGINE_PHASES}
    bad = {k: (got[k], ph[k]) for k in V.ENGINE_PHASES if got[k] != ph[k]}
    total = E.cycles(cnt)
    print("{}: {}  twin total {}  colour differs {} depth differs {} first {}  "
          "phases differing {}  nvc {:.1f} s".format(name, line, total, nc, nd, first, bad, secs))
    assert " PASS" in line, line
    assert nc == 0 and nd == 0, "{} colour and {} depth words differ, first {}".format(nc, nd, first)
    assert not bad, "phase cycles (got, twin): {}".format(bad)
    assert V.field(line, "total") == total and V.field(line, "elapsed") == total
    assert V.field(line, "heading") == heading
    return cnt


@pytest.mark.slow
@pytest.mark.nvc
@pytest.mark.parametrize("stem", ["sim3d_cruising", "sim3d_station_stop",
                                  "sim3d_perfect_stop", "sim3d_curve"])
def test_job_equals_the_twin(stem):
    check("ge_" + stem, V.sim3d()[stem].pos_mm)


@pytest.mark.slow
@pytest.mark.nvc
def test_job_with_drops_equals_the_twin():
    cnt = check("ge_drop", V.sim3d()["sim3d_curve"].pos_mm, limit=700)
    assert cnt["drops"] > 10


@pytest.mark.nvc
def test_empty_job_is_the_clear_and_the_scene():
    """Off-path case F3 (ruling R68 b): every candidate invisible (the test-only
    G_EMPTY; the twin's scene._visible false). The list is empty, the buffer is
    the clear's, and the job's cycles are the clear's and the scene's exactly:
    no cycle outside a phase."""
    cnt = check("ge_empty", V.sim3d()["sim3d_cruising"].pos_mm, empty=True)
    ph = E.phases(cnt)
    assert cnt["candidates"] > 100 and cnt["list"] == 0
    assert E.cycles(cnt) == ph["clear"] + ph["scene"]
