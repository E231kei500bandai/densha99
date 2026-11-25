"""Stage 1b M5: gpu_face against hud.overlay's layers (numerals and their
shadows, the labels, the banner pill and its text): the four shots, every
banner in both blink phases, overspeed, leading-zero distance and speed.
Both where the face draws (face_on) and the colour it draws.

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: none.

    pytest tests/vhdl/test_vhdl_gpu_face.py      (~15 s)
"""
import pytest

import gpu1b_vec as V


@pytest.mark.nvc
def test_face_rows_equal_the_twin():
    views = V.face_views()
    line, res, secs = V.replay_face("gface", views, V.FACE_ROWS)
    bad, first = 0, None
    for k, y, gon, gc, won, wc in res:
        g = [c if o else -1 for o, c in zip(gon, gc)]
        w = [c if o else -1 for o, c in zip(won, wc)]
        if g != w:
            bad += 1
            if first is None:
                x = next(i for i, (a, b) in enumerate(zip(g, w)) if a != b)
                first = (k, y, x, g[x], w[x])
    drawn = sum(sum(r[4]) for r in res)
    print("{}  view rows {} differing {} first (view, row, col, got, want) {}  pixels drawn {}  "
          "nvc {:.1f} s".format(line, len(res), bad, first, drawn, secs))
    assert " PASS" in line and V.field(line, "n") == len(res), line
    assert bad == 0, "{} of {} view rows differ, first {}".format(bad, len(res), first)
    assert drawn > 20000
