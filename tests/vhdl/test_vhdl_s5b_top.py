"""Stage 5b: densha_top with gpu_video, the 3D picture (ruling R73).

Drafted with generative AI (Claude Opus, Coder99 session).

M1: build.tcl's source list analyses under nvc in its own order, and the top
elaborates in both builds (G_3D true and false). The flat build's pins are the Stage 5a
tests (tests/vhdl/test_vhdl_s5_top.py, tb_s5_top's default G_3D false).
"""
import os
import re

import pytest

import nvc_util
import test_vhdl_s5_top as S5

ROOT = os.path.dirname(nvc_util.SRC)
BUILD = os.path.join(ROOT, "scripts", "build.tcl")


def build_sources():
    with open(BUILD) as f:
        m = re.search(r"set sources \{(.*?)\}", f.read(), re.S)
    return [os.path.join(ROOT, p) for p in m.group(1).split()]


@pytest.mark.nvc
def test_build_order_analyses():
    """Vivado reads the files in this order; nvc must accept the same order (each unit
    analysed after everything it uses). The clock wrapper (src/xilinx/) needs Xilinx's
    UNISIM library, which nvc has not, so the simulation stand-in takes its place."""
    files, stand_in = [], os.path.join(nvc_util.HERE, "sim_clk_wiz_0.vhd")
    for f in build_sources():
        if os.sep + "xilinx" + os.sep in f:
            if stand_in not in files:
                files.append(stand_in)
        else:
            files.append(f)
    assert files[-1].endswith("densha_top.vhd") and stand_in in files
    nvc_util.analyse(files, "s5b_order")


def _elaborate(name, g3d):
    d, _ = nvc_util.analyse(S5.FILES, name)
    work = os.path.join(d, "work")
    gen = ["-gSTIM=x", "-gOUTF=x", "-gDUMP_PREFIX=x", "-gG_3D={}".format(g3d)]
    rc, out, _ = nvc_util._run([nvc_util.NVC, nvc_util.STD, "--work=work:" + work, "-e"] + gen
                               + ["tb_s5_top"], d, 600)
    assert rc == 0, out[-4000:]


@pytest.mark.nvc
@pytest.mark.parametrize("g3d", ["true", "false"])
def test_top_elaborates_in_both_builds(g3d):
    _elaborate("s5b_elab_" + g3d, g3d)


def test_system_simulation_defaults_to_the_flat_build():
    """The Stage 5a pin tests keep testing the flat picture through the new top; the 3D
    runs ask for G_3D true by name."""
    with open(os.path.join(nvc_util.HERE, "tb_s5_top.vhd")) as f:
        text = f.read()
    assert re.search(r"G_3D\s*:\s*boolean\s*:=\s*false", text)
    assert re.search(r"G_FLAT\s*:\s*boolean\s*:=\s*true", text)
    assert "generic map (G_3D => G_3D, G_FLAT => G_FLAT)" in text
