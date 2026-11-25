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

WAIT_SLOW = 40          # G_HEAD_SLOW of the wait test


def check(name, pos, look=G.LOOK_DEFAULT, limit=None, empty=False, slow=0, reset=None):
    """reset: (cycle, pos A): job A is reset in that cycle and the job for pos follows."""
    buf, cnt, heading = V.record_job(pos, look, limit, empty, slow)
    if reset is None:
        line, col, dep, secs = V.replay_job(name, pos, look, limit, empty=empty, slow=slow)
    else:
        line, col, dep, secs = V.replay_job(name, reset[1], look, limit, empty=empty, slow=slow,
                                            rst_at=reset[0], pos_b=pos)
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


@pytest.mark.slow
@pytest.mark.nvc
def test_job_waits_for_a_head_search_longer_than_an_instance():
    """Ruling R71 (4): after the drop rule, the head search walks the dropped
    entries one a cycle; a run longer than an instance left the engine idle with
    no job_done. With the test-only G_HEAD_SLOW the walk outlasts instances here:
    the engine waits for the head (and for fin after the last), the job ends,
    the wait is charged to the drop phase (engine.head_wait), and the phase sum
    equals the elapsed cycles."""
    cnt = check("ge_wait", V.sim3d()["sim3d_curve"].pos_mm, limit=700, slow=WAIT_SLOW)
    assert cnt["head_wait"] > 0


@pytest.mark.slow
@pytest.mark.nvc
@pytest.mark.parametrize("at", [40000, 84300, 200000, 250000, 300000])
def test_reset_mid_job_then_a_new_job_equals_the_twin(at):
    """Ruling R71 (5): the curve's job reset in its clear, its scene, or its draw
    (cycle `at`); the cruising job started in the next cycle equals the twin's alone:
    its buffer (no write of the old job survives), every phase, elapsed."""
    v = V.sim3d()
    check("ge_rst{}".format(at), v["sim3d_cruising"].pos_mm,
          reset=(at, v["sim3d_curve"].pos_mm))
