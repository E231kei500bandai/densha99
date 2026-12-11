"""Stage 5b: the 3D reference behind the pins (tools/densha/top3d.py) is engine.run_frames
with a segment's frame 0 in front, and its probe predictions follow the same sequence.

Drafted with generative AI (Claude Opus, Coder99 session).
"""
import numpy as np

from densha import top3d as T3
from densha import top_drive as T
from densha.gpu import consts as G
from densha.gpu import engine as E
from densha.gpu import raster as R
from densha.gpu import scanout as SO


def _moving_views():
    s = T.full_plan().segs[0]
    return [r.out.view for r in s.recs[126:131]]       # the train starting: pos 0, 0, 1, 2, 3


def test_frames_are_run_frames_after_an_empty_frame_0():
    views = _moving_views()
    assert len(set(v.pos_mm for v in views)) > 2
    got = T3.frames(views, range(len(views)))
    want = E.run_frames(views)
    assert np.array_equal(got[0], SO.compose(R.Buffers(), views[0], G.LOOK_DEFAULT,
                                             hud_state=SO.hud_seq(views[:1])[0]))
    for k in range(1, len(views)):
        assert np.array_equal(got[k], want[k - 1]), k


def test_probe_predictions_on_the_route():
    views = _moving_views()
    e0 = 1000
    pr = T3.probes(views, e0)
    n = len(views)
    assert pr["J"] == [e0 + k * T.F for k in range(n)]
    assert pr["W"] == [e0 + k * T.F for k in range(1, n)]
    assert pr["FV"] == [(e0 + k * T.F, 0 if k < 2 else 1, 0) for k in range(n)]
    for k, jd in enumerate(pr["JD"]):
        assert e0 + k * T.F < jd < e0 + (k + 1) * T.F - 1      # every job ends in its frame
