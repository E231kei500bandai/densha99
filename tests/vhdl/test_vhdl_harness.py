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
from densha import fixtures as FX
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


@pytest.mark.nvc
@pytest.mark.parametrize("where", ["restart_div", "restart_mul"])
def test_restart_in_the_middle_of_the_object_engine(where):
    """A second setup landing mid-divide or mid-multiply restarts from the newer
    view; nothing of the abandoned object survives."""
    a, b = FX.STATION_STOP, FX.CRUISING
    want, _ = twin0.render_many({"b": b}, "restart")
    got, _, _ = VH.run("h_" + where, a, b, scenario=where)
    VH.assert_same(want["b"], got[0], where)


@pytest.mark.nvc
def test_renderer_reset_mid_frame():
    """Renderer reset for 3 cycles at row 300 of frame 0 (vga_timing runs on):
    only the pixels in the pipeline then (cols 100-RENDER_LATENCY .. 102) go
    dark; frame 1 is the reset view (VIEW_ZERO)."""
    a = FX.STATION_STOP
    want, _ = twin0.render_many({"a": a, "zero": View()}, "rreset")
    got, _, _ = VH.run("h_rreset", a, scenario="rreset", frames=2, RESET_COL=100)
    lo, hi = 100 - 8, 100 + 3          # RENDER_LATENCY <= 8
    f0 = got[0].copy()
    hit = f0[300, lo:hi].copy()
    f0[300, lo:hi] = want["a"][300, lo:hi]
    VH.assert_same(want["a"], f0, "rreset: frame 0 away from the reset pixels")
    assert (hit == 0).sum() >= 3, "rreset: the reset cycles did not blank row 300: {}".format(hit)
    VH.assert_same(want["zero"], got[1], "rreset: frame 1")


def test_unexpected_warnings_fail_the_run():
    trunc = ("** Warning: 12us+3: NUMERIC_STD.TO_UNSIGNED: vector truncated\n"
             "   Process :tb:dut:_p0 at x.vhd:1\n")
    t0 = ('** Warning: 0ms+0: NUMERIC_STD."=": metavalue detected, returning FALSE\n'
          "   Function ...\n")
    nvc_util.check_warnings(t0)
    with pytest.raises(nvc_util.NvcError):
        nvc_util.check_warnings(t0 + trunc)


@pytest.mark.nvc
def test_truncation_in_a_real_run_fails():
    d = nvc_util.build_dir("h_trunc")
    tb = os.path.join(d, "tb_trunc.vhd")
    with open(tb, "w") as f:
        # n is a signal so the conversion is not folded away at analysis
        f.write("library ieee; use ieee.numeric_std.all;\nentity tb_trunc is end entity;\n"
                "architecture a of tb_trunc is\n  signal u : unsigned(7 downto 0);\n"
                "  signal n : natural := 300;\nbegin\n  process\n  begin\n"
                "    wait for 1 ns;\n    u <= to_unsigned(n, 8);\n    wait;\n  end process;\n"
                "end architecture;\n")
    with pytest.raises(nvc_util.NvcError) as e:
        nvc_util.simulate([tb], "tb_trunc", "h_trunc")
    assert "truncat" in str(e.value).lower()


@pytest.mark.nvc
@pytest.mark.parametrize("old,new,msg", [
    ("constant FRAME_SETUP_BUDGET : integer := 16896;",
     "constant FRAME_SETUP_BUDGET : integer := 200;", "worst case exceeds FRAME_SETUP_BUDGET"),
    ("constant HILL_BITS : integer := 6;", "constant HILL_BITS : integer := 5;", "HILL does not fit"),
], ids=["budget", "hill_bits"])
def test_a_constant_that_outgrows_its_width_stops_elaboration(old, new, msg):
    def edit(text):
        assert old in text
        return text.replace(old, new)
    with pytest.raises(nvc_util.NvcError) as e:
        VH.run("h_chk_" + msg.split()[0], VIEW_B, edit_pkg=edit)
    assert msg in str(e.value) and "run failed" not in str(e.value), str(e.value)[-800:]
