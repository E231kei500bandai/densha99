"""Stage 1b M5: gpu_video, the whole 3D picture: vga_timing, densha_render (3D
build), the engine, frame sequencing, both buffers, scan-out with the sky and
the sight, the HUD face. Pixels are located from the output sync.

For each of the four shots, frame 0 (before the first swap: the sky and the
HUD over no picture) equals scanout.compose of an empty buffer, and frame 1
equals the pinned docs/shots/<shot>.rgb12 (engine.render_view's frame).

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: tests/vhdl/test_vhdl_render.py.

    pytest tests/vhdl/test_vhdl_gpu_video.py      (four shots, two frames each: ~8 min)
"""
import pytest

import gpu1b_vec as V
from densha.gpu import consts as G
from densha.gpu import raster as R
from densha.gpu import scanout as SO

STEMS = ["sim3d_cruising", "sim3d_station_stop", "sim3d_perfect_stop", "sim3d_curve"]


@pytest.mark.nvc
@pytest.mark.parametrize("stem", STEMS)
def test_composed_frames_equal_the_twin(stem):
    view = V.sim3d()[stem]
    (f0, f1), secs = V.replay_video("gv_" + stem, view, frames=2)
    n0, first0 = V.frame_diff(SO.compose(R.Buffers(), view, G.LOOK_DEFAULT), f0)
    n1, first1 = V.frame_diff(V.shot(stem), f1)
    print("{}: frame 0 (no picture) differs {} first {}; frame 1 vs the pinned shot differs {} "
          "first (row, col, got, want) {}  nvc {:.1f} s".format(stem, n0, first0, n1, first1, secs))
    assert n0 == 0, "frame 0: {} pixels differ, first {}".format(n0, first0)
    assert n1 == 0, "frame 1: {} pixels differ, first {}".format(n1, first1)
