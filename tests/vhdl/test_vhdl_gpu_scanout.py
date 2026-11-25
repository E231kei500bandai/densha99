"""Stage 1b M5: gpu_scanout (front-buffer read, key to sky, the 'h' smoothing,
the sight brackets) and its sky against scanout.scene_rows: the cruising
buffer over every row of the view, the curve buffer with the sight on, and an
invalid front buffer (after reset: the sky alone).

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: none.

    pytest tests/vhdl/test_vhdl_gpu_scanout.py      (~1 min)
"""
import pytest

import gpu1b_vec as V
from densha.gpu import consts as G


def check(name, stem, sight, valid, first, last):
    buf, _, heading = V.record_job(V.sim3d()[stem].pos_mm)
    line, res, secs = V.replay_scan(name, buf.colour, heading, sight, valid, first, last)
    n, f = V.first_row_diff(res)
    print("{}: {}  heading {} rows {} differing {} first (row, col, got, want) {}  nvc {:.1f} s".format(
        name, line, heading, len(res), n, f, secs))
    assert " PASS" in line and V.field(line, "n") == last - first + 1, line
    assert n == 0, "{} of {} rows differ, first {}".format(n, len(res), f)


@pytest.mark.nvc
def test_every_view_row_of_the_cruising_buffer():
    check("gso_cruising", "sim3d_cruising", False, True, G.VIEW_TOP, G.VIEW_TOP + 2 * G.BH - 1)


@pytest.mark.nvc
def test_sight_over_the_curve_buffer():
    check("gso_sight", "sim3d_curve", True, True, 430, 470)


@pytest.mark.nvc
def test_invalid_front_buffer_shows_the_sky():
    check("gso_invalid", "sim3d_station_stop", False, False, 225, 250)
