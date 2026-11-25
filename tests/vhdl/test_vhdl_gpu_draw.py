"""Stage 1b M3: a frame's instance list (the twin's scene build) through gpu_draw,
the vertex stage, triangle fetch, near clip, setup, rasteriser and pixel pipeline,
into gpu_fb. The 400 x 210 buffers must equal the twin's, every setup's record
must equal raster_record of the twin's Setup, and the instance, vertex, skip,
clip, setup, span, pixel and drain cycles must equal engine.phases.

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: tests/vhdl/test_vhdl_gpu_raster.py.

    pytest tests/vhdl/test_vhdl_gpu_draw.py      (four frames, off path, blocks: ~2 min)
"""
import pytest

import gpu1b_vec as V
from densha.gpu import consts as G
from densha.gpu import engine as E


def check_draw(stem, look=G.LOOK_DEFAULT, flat=True):
    entries, setups, buf, cnt = V.record_draw(V.sim3d()[stem], look)
    check("gd_" + stem + ("" if flat else "_blocks"), entries, setups, buf, cnt, look, flat)


def check(name, entries, setups, buf, cnt, look, flat=True):
    line, col, dep, trace, counts, secs = V.replay_draw(name, entries, look, flat)
    nc, nd, first = V.compare_buffers(col, dep, buf)
    ns, sfirst = V.compare_setups(trace, setups)
    ph = E.phases(cnt)
    want = {k: ph[k] for k in V.PHASES}
    bad = {k: (counts[k], want[k]) for k in V.PHASES if counts[k] != want[k]}
    print("{}: {}  setups {} differ {} first {}  colour differs {} depth differs {} "
          "first {}  phases differing {}  nvc {:.1f} s".format(
              name, line, len(setups), ns, sfirst, nc, nd, first, bad, secs))
    assert " PASS" in line, line
    assert V.field(line, "n") == len(entries)
    assert ns == 0, "{} of {} setups differ, first {}".format(ns, len(setups), sfirst)
    assert nc == 0 and nd == 0, "{} colour and {} depth words differ, first {}".format(
        nc, nd, first)
    assert not bad, "phase cycles (got, twin): {}".format(bad)


@pytest.mark.slow
@pytest.mark.nvc
@pytest.mark.parametrize("stem", ["sim3d_cruising", "sim3d_station_stop",
                                  "sim3d_perfect_stop", "sim3d_curve"])
def test_frame_equals_the_twin(stem):
    check_draw(stem)


@pytest.mark.nvc
def test_off_path_instances_equal_the_twin():
    """Instances the scene build never emits (V.OFF_PATH): lines across the near
    plane (skipped), ground, a tower and sleepers across it (clipped into one and
    two triangles), a vertex outside the camera formats, an instance wholly
    behind, mirrored and yawed instances, a two-sided marker seen from behind."""
    entries = V.off_path_entries()
    setups, buf, cnt = V.record_entries(entries)
    assert cnt["clipped"] > 0 and cnt["clip_divides"] > cnt["clipped"] and cnt["culled"] > 0
    check("gd_off_path", entries, setups, buf, cnt, G.LOOK_DEFAULT)


@pytest.mark.slow
@pytest.mark.nvc
def test_block_memories_frame_equals_the_twin():
    """The curve frame with every memory in its block form (G_FLAT false)."""
    check_draw("sim3d_curve", flat=False)
