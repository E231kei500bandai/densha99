"""The frame harness and the setup control (ruling R33), on the real renderer;
expected frames come from the tagged Stage 0 twin (twin0.py).

Drafted with generative AI (Claude Opus, Stage 1 coder session).
Each run also asserts, inside the testbench: sync-edge alignment, rgb = 0
outside the active area, no metavalues, frame setup <= 16 896 cycles and idle
by row 627's line_tick, line setup <= 240 cycles."""
import os

import pytest

import nvc_util
import twin0
import vhdl_harness as VH
from densha.view import View, Mode, Aspect, Banner

# every field non-zero and distinct, widest fields at full width
VIEW_A = View(mode=Mode.M_SCORE, frame_ctr=0xA5, pos_mm=0xABCDEF, leg=1, speed_bcd=0x987,
              dist_bcd=0x1234, err_bcd=0xFED, err_over=1, dock=1, sw=0xC3A5, gap_mask=0x5A3C,
              p_notch=6, b_notch=15, eb_armed=1, eb_dump=1, power_cut=1, overspeed=1, ats=1,
              aspect=Aspect.A_RED, limit_bcd=0x95, time_bcd=0x2471, time_late=1,
              score_bcd=0xFFFFFF, banner=Banner.BN_TIME_OVER, wipe=1023, rank=7,
              fx_flash=1, fx_shake=1)
VIEW_B = View(mode=Mode.M_RUN, pos_mm=500_000, speed_bcd=0x085, wipe=600, score_bcd=0x001250,
              sw=0xF800, p_notch=5, aspect=Aspect.A_GREEN)

_WANT = {}


def want(name):
    if not _WANT:
        frames, _ = twin0.render_many({"a": VIEW_A, "b": VIEW_B, "zero": View()}, "harness")
        _WANT.update(frames)
    return _WANT[name]


@pytest.mark.nvc
def test_view_a_frame_matches_twin():
    got, stats, secs = VH.run("h_normal", VIEW_A)
    VH.save_png(got[0], os.path.join(nvc_util.BUILD, "h_normal", "frame0.png"))
    VH.assert_same(want("a"), got[0], "view A")
    print("harness frame: {:.1f} s, frame setup {} cycles, line setup {} cycles".format(
        secs, stats["fs_max"], stats["ls_max"]))


@pytest.mark.nvc
def test_no_setup_draws_the_zero_view():
    got, _, _ = VH.run("h_nosetup", VIEW_A, scenario="nosetup")
    VH.assert_same(want("zero"), got[0], "no setup")


@pytest.mark.nvc
def test_setup_while_busy_restarts_with_the_newer_view():
    got, _, _ = VH.run("h_restart", VIEW_A, VIEW_B, scenario="restart", RESTART_GAP=10)
    VH.assert_same(want("b"), got[0], "restart")


@pytest.mark.nvc
def test_setup_during_active_video_waits_for_vblank():
    got, _, _ = VH.run("h_defer", VIEW_A, VIEW_B, scenario="defer", frames=2)
    VH.assert_same(want("a"), got[0], "defer: frame under the pulse")
    VH.assert_same(want("b"), got[1], "defer: next frame")


@pytest.mark.nvc
def test_alignment_follows_the_sync_not_the_constant():
    """RENDER_LATENCY 3 -> 6: the testbench finds the pixels by the sync edges,
    so the frame is unchanged and still aligned."""
    def edit(text):
        old = "constant RENDER_LATENCY : integer := 3;"
        assert old in text
        return text.replace(old, "constant RENDER_LATENCY : integer := 6;")
    got, _, _ = VH.run("h_latency6", VIEW_A, edit_pkg=edit)
    VH.assert_same(want("a"), got[0], "latency 6")


@pytest.mark.nvc
def test_view_field_over_width_is_rejected():
    d = nvc_util.build_dir("h_badview")
    pkg = VH.write_const_pkg(d)
    path = os.path.join(d, "bad.txt")
    VH.write_view(VIEW_A, path)
    lines = open(path).read().splitlines()
    lines[2] = "{} pos_mm".format(1 << 24)
    open(path, "w").write("\n".join(lines) + "\n")
    with pytest.raises(nvc_util.NvcError) as e:
        nvc_util.simulate(VH.sources(pkg), "tb_render_frame", "h_badview",
                          generics=dict(VIEW_A=path, DUMP_PREFIX=os.path.join(d, "x")))
    assert "does not fit" in str(e.value)


def test_compare_reports_count_and_first_pixel():
    import numpy as np
    a = np.zeros((600, 800), dtype=np.uint16)
    b = a.copy()
    b[7, 9] = 0xABC
    b[300, 1] = 1
    assert VH.compare(a, b) == (2, (7, 9, "000", "ABC"))
    assert VH.compare(a, a) == (0, None)
