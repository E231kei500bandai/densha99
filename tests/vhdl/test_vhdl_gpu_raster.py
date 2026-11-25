"""Stage 1b M2, the Early Run: the twin's raster records of whole frames through
gpu_raster, gpu_pixel and gpu_fb; the 400 x 210 colour and depth buffers must
equal the twin's, and span + pixel + drain cycles must equal COST's charges.

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: none.

    pytest tests/vhdl/test_vhdl_gpu_raster.py      (four frames and the edge cases, ~45 s)
"""
import pytest

import gpu1b_vec as V
from densha.gpu import consts as G
from densha.gpu import engine as E

RASTER_SRC = V.RASTER_SRC
sim3d = V.sim3d
replay = V.replay


def check(name, recs, buf, cnt, look, flat=True):
    line, col, dep, secs = replay(name, recs, look, flat)
    nc, nd, first = V.compare_buffers(col, dep, buf)
    ph = E.phases(cnt)
    want = ph["spans"] + ph["pixels"] + ph["drain"]
    print("{}: {}  colour differs {} depth differs {} first {}  twin span+pixel+drain {}  "
          "nvc {:.1f} s".format(name, line, nc, nd, first, want, secs))
    assert " PASS" in line, line
    assert nc == 0 and nd == 0, "{}: {} colour and {} depth words differ, first {}".format(
        name, nc, nd, first)
    assert V.field(line, "span_pix_drain") == want
    assert V.field(line, "clear") == ph["clear"]
    return line, col


def check_frame(stem, flat=True, look=G.LOOK_DEFAULT):
    recs, buf, cnt = V.record_frame(sim3d()[stem], look)
    return check("gr_" + stem + ("" if flat else "_blocks"), recs, buf, cnt, look, flat)


@pytest.mark.nvc
def test_early_run_cruising_buffer_equals_the_twin():
    check_frame("sim3d_cruising")


@pytest.mark.nvc
@pytest.mark.parametrize("stem", ["sim3d_station_stop", "sim3d_perfect_stop", "sim3d_curve"])
def test_buffer_equals_the_twin(stem):
    check_frame(stem)


@pytest.mark.nvc
@pytest.mark.parametrize("dither", G.DITHERS)
def test_edge_cases_equal_the_twin(dither):
    """Depth tie, emissive, cut-out (and two-sided), clipping on all four sides,
    guard-band vertices, solid and partial fog, a one-row mip level, rebased u/v,
    a sliver and a one-pixel triangle; under each dither."""
    look = G.LOOK_DEFAULT._replace(dither=dither)
    recs, buf, cnt = V.record_cases(look=look)
    assert len(recs) == len(V.EDGE_CASES)
    assert sum(r[57] for r in recs) >= 1 and sum(r[56] for r in recs) >= 2    # emit, cut
    assert sum(1 for r in recs if r[3] == 0 and r[1] > r[0]) >= 1             # a reload
    check("gr_cases_" + dither, recs, buf, cnt, look)


@pytest.mark.nvc
def test_block_memories_give_the_same_buffer():
    """The synthesis form of every memory (G_FLAT = false) on the cruising frame."""
    check_frame("sim3d_cruising", flat=False)
