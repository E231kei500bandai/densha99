"""Stage 1b M5, M6: gpu_video, the whole 3D picture: vga_timing, densha_render (3D
build), the engine, frame sequencing, both buffers, scan-out with the sky and
the sight, the HUD face. Pixels are located from the output sync.

M5: for each of the four shots, frame 0 (before the first swap: the sky and the
HUD over no picture) equals scanout.compose of an empty buffer, and frame 1
equals engine.run_frames' first (the picture). From Stage 5c's switch-over
(R136) the HUD is gpu_hud's, its state stepped once a frame from reset
(scanout.hud_seq), so frame k carries the state after k + 1 steps: the
pinned shots (the state settled) are no longer frame 1 of a run from reset.
M6, off the booked path, each frame against engine.run_frames: a view changing
every frame, a job overrunning its frame (the test-only G_STALL: the front
buffer shown again, never a torn one), a setup pulse late in vblank (held to
the next one), gpu_video reset in mid-frame; one frame with every memory in its
block form; and the fallback (G_3D false), the flat Stage 0 frames.

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: tests/vhdl/test_vhdl_render.py.

    pytest tests/vhdl/test_vhdl_gpu_video.py -m "not slow"   the fallback (~30 s)
    pytest tests/vhdl/test_vhdl_gpu_video.py                 everything (~20 min)
"""
import pytest

import gpu1b_vec as V
from densha import fixtures as FX
from densha.gpu import consts as G
from densha.gpu import engine as E
from densha.gpu import raster as R
from densha.gpu import scanout as SO

STEMS = ["sim3d_cruising", "sim3d_station_stop", "sim3d_perfect_stop", "sim3d_curve"]


def empty(view):
    """Frame 0 after reset: no picture, the HUD stepped once."""
    return SO.compose(R.Buffers(), view, G.LOOK_DEFAULT, hud_state=SO.hud_seq([view])[0])


def first(view):
    """Frame 1 after reset with the view held: the picture, the HUD stepped twice."""
    return E.run_frames([view, view])[0]


def same(what, want, got):
    n, first = V.frame_diff(want, got)
    print("  {}: {} pixels differ, first (row, col, got, want) {}".format(what, n, first))
    assert n == 0, "{}: {} pixels differ, first {}".format(what, n, first)


@pytest.mark.nvc
@pytest.mark.slow
@pytest.mark.parametrize("stem", STEMS)
def test_composed_frames_equal_the_twin(stem):
    view = V.sim3d()[stem]
    (f0, f1), secs = V.replay_video("gv_" + stem, view, frames=2)
    print("{}: nvc {:.1f} s".format(stem, secs))
    same("frame 0 (no picture)", empty(view), f0)
    same("frame 1 (the picture)", first(view), f1)


@pytest.mark.nvc
@pytest.mark.slow
def test_view_changing_every_frame():
    """Off-path case F9: three views, each set up after its tick; frame k shows view
    k's HUD over view k - 1's picture."""
    v = V.sim3d()["sim3d_cruising"]
    views = [v.replace(pos_mm=v.pos_mm + 9000 * k, frame_ctr=(v.frame_ctr + k) & 255,
                       dist_bcd=(0x0450, 0x0441, 0x0432)[k]) for k in range(3)]
    frames, secs = V.replay_video("gv_sequence", views)
    want = E.run_frames(views)
    print("sequence: nvc {:.1f} s".format(secs))
    same("frame 0", empty(views[0]), frames[0])
    for k in (1, 2):
        same("frame {}".format(k), want[k - 1], frames[k])


@pytest.mark.nvc
@pytest.mark.slow
def test_overrun_shows_the_front_buffer_again():
    """Off-path case F1: the job takes STALL more cycles than its phases, past the
    next tick: frame 1 repeats the empty front buffer, frame 2 shows the picture;
    run_frames with that job length agrees."""
    v = V.sim3d()["sim3d_cruising"]
    _, cnt, _ = V.record_job(v.pos_mm)
    stall = 400000
    job = E.cycles(cnt) + stall
    assert job > G.FRAME_CYCLES
    frames, secs = V.replay_video("gv_stall", v, frames=3, STALL=stall)
    want = E.run_frames([v, v, v], cycles_override=[job] * 3)
    print("stall: job {} cycles, nvc {:.1f} s".format(job, secs))
    same("frame 0", empty(v), frames[0])
    same("frame 1 (the job not finished: empty again)", want[0], frames[1])
    same("frame 2 (the picture)", want[1], frames[2])


@pytest.mark.nvc
@pytest.mark.slow
def test_late_setup_waits_for_the_next_vblank():
    """Off-path case F8: view B's setup arrives at row 620, after the start window:
    frame 1 is still drawn (HUD and job) from A, frame 2 has B's HUD over A's
    picture."""
    a = V.sim3d()["sim3d_station_stop"]
    b = V.sim3d()["sim3d_perfect_stop"]
    frames, secs = V.replay_video("gv_late", a, frames=3, view_b=b, SCENARIO="late")
    want = E.run_frames([a, a, b])
    print("late: nvc {:.1f} s".format(secs))
    same("frame 0", empty(a), frames[0])
    same("frame 1", want[0], frames[1])
    same("frame 2", want[1], frames[2])


@pytest.mark.nvc
@pytest.mark.slow
def test_reset_in_mid_frame_starts_over():
    """Off-path case F7: gpu_video reset at row 300 of frame 1, in the middle of the
    curve's job; from frame 2 the view is cruising (ruling R71: two views, so a buffer
    mixing the old job's writes with the new would show). Frame 2 shows no picture
    (no swap, the front buffer invalid) under cruising's HUD; frame 3 the cruising
    shot: after a reset the next tick starts over, as the twin's first tick does."""
    a, b = V.sim3d()["sim3d_curve"], V.sim3d()["sim3d_cruising"]
    frames, secs = V.replay_video("gv_reset", a, frames=4, view_b=b, SCENARIO="reset",
                                  RESET_FRAME=1)
    print("reset: nvc {:.1f} s".format(secs))
    same("frame 2 (after the reset: no picture)", empty(b), frames[2])
    same("frame 3 (the new view's picture)", first(b), frames[3])


@pytest.mark.nvc
@pytest.mark.slow
def test_block_memories_frame_equals_the_twin():
    """The curve shot with every memory in its block form (G_FLAT false)."""
    v = V.sim3d()["sim3d_curve"]
    (f0, f1), secs = V.replay_video("gv_blocks", v, frames=2, FLAT="false")
    print("blocks: nvc {:.1f} s".format(secs))
    same("frame 1 (the picture)", first(v), f1)


@pytest.mark.nvc
@pytest.mark.parametrize("shot", ["cruising", "station_stop", "perfect_stop", "calibration"])
def test_fallback_is_the_flat_frame(shot):
    """gpu_video with G_3D false (ruling R37's fallback): the flat Stage 0 frame."""
    view = FX.CRUISING if shot == "cruising" else FX.SHOTS["sim_" + shot]
    (f0,), secs = V.replay_video("gv_flat_" + shot, view, frames=1, g3d=False)
    print("fallback {}: nvc {:.1f} s".format(shot, secs))
    same("the flat frame", V.shot("sim_" + shot), f0)
