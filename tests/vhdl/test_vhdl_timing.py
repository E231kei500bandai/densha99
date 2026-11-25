"""vga_timing under nvc: tb_vga_timing asserts every rule in its header.

Drafted with generative AI (Claude Opus, Stage 1 coder session)."""
import os

import pytest

import nvc_util


@pytest.mark.nvc
def test_vga_timing():
    files = [os.path.join(nvc_util.SRC, "vga_timing.vhd"),
             os.path.join(nvc_util.HERE, "tb_vga_timing.vhd")]
    out, secs, _ = nvc_util.simulate(files, "tb_vga_timing", "vga_timing",
                                     generics=nvc_util.timing_generics())
    assert "TB_VGA_TIMING PASS" in out, out[-2000:]
    # 2 x (2 frames) after each reset + the mid-frame stretch
    assert "cycles=" in out
