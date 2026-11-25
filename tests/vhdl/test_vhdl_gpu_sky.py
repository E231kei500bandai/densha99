"""Stage 1b M5: gpu_sky against sky.row: every sky row at two headings, a
spread of rows (clouds, hills, the horizon, below it) at seven more headings
including both pan extremes and the wrap.

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: none.

    pytest tests/vhdl/test_vhdl_gpu_sky.py      (~10 s)
"""
import pytest

import gpu1b_vec as V


@pytest.mark.nvc
def test_sky_rows_equal_the_twin():
    cases = V.sky_cases()
    line, res, secs = V.replay_sky("gsky", cases)
    n, first = V.first_row_diff(res)
    print("{}  rows {} differing {} first (heading, row, col, got, want) {}  nvc {:.1f} s".format(
        line, len(res), n, first, secs))
    assert " PASS" in line and V.field(line, "n") == len(cases), line
    assert n == 0, "{} of {} rows differ, first {}".format(n, len(res), first)
