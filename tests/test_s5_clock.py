"""Stage 5a: the clock wrapper gives exactly 40 MHz with the MMCM inside its
-1 speed-grade limits, and the simulation stand-in has the same ports and period.

Drafted with generative AI (Claude Opus, Stage 5 coder session).

Limits (DS181, Artix-7 data sheet, MMCM switching characteristics, speed grade -1;
from memory, not in the local materials): F_PFD 10..450 MHz, F_VCO 600..1200 MHz,
CLKFBOUT_MULT_F 2.000..64.000 and CLKOUT0_DIVIDE_F 1.000..128.000 in steps of 1/8.
"""
import glob
import os
import re
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WIZ = os.path.join(ROOT, "src", "xilinx", "clk_wiz_0_clk_wiz.vhd")
WRAP = os.path.join(ROOT, "src", "xilinx", "clk_wiz_0.vhd")
SIM = os.path.join(ROOT, "tests", "vhdl", "sim_clk_wiz_0.vhd")


def generics():
    with open(WIZ) as f:
        src = f.read()
    g = {}
    for k in ("DIVCLK_DIVIDE", "CLKFBOUT_MULT_F", "CLKOUT0_DIVIDE_F", "CLKIN1_PERIOD"):
        m = re.search(r"\b" + k + r"\s*=>\s*([0-9.]+)", src)
        assert m, k
        g[k] = Fraction(m.group(1))
    return g


def test_exactly_40mhz_inside_mmcm_limits():
    g = generics()
    fin = Fraction(1000, 1) / g["CLKIN1_PERIOD"]          # MHz from ns
    assert fin == 100
    pfd = fin / g["DIVCLK_DIVIDE"]
    vco = pfd * g["CLKFBOUT_MULT_F"]
    out = vco / g["CLKOUT0_DIVIDE_F"]
    assert out == 40, "CLKOUT0 = {} MHz".format(float(out))
    assert 10 <= pfd <= 450
    assert 600 <= vco <= 1200, "VCO {} MHz".format(float(vco))
    for k, lo, hi in (("CLKFBOUT_MULT_F", 2, 64), ("CLKOUT0_DIVIDE_F", 1, 128)):
        assert lo <= g[k] <= hi and (g[k] * 8).denominator == 1


def entity_ports(path, name):
    with open(path) as f:
        src = re.sub(r"--[^\n]*", "", f.read())
    m = re.search(r"entity\s+" + name + r"\s+is\s+port\s*\((.*?)\)\s*;\s*end", src, re.S | re.I)
    assert m, (path, name)
    out = []
    for decl in m.group(1).split(";"):
        ids, typ = decl.split(":", 1)
        for n in ids.split(","):
            out.append((n.strip().lower(), " ".join(typ.split()).lower()))
    return out


def test_wrapper_brings_out_locked_and_stand_in_matches():
    want = [("clk_in1", "in std_logic"), ("clk_out1", "out std_logic"), ("locked", "out std_logic")]
    assert entity_ports(WRAP, "clk_wiz_0") == want
    assert entity_ports(WIZ, "clk_wiz_0_clk_wiz") == want
    assert entity_ports(SIM, "clk_wiz_0") == want


def test_stand_in_period_is_25ns():
    with open(SIM) as f:
        src = f.read()
    assert re.search(r"HALF_PERIOD\s*:\s*time\s*:=\s*12\.5\s*ns", src)


def test_vendor_files_are_outside_the_src_lint_glob():
    flat = [os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "src", "*.vhd"))]
    assert "clk_wiz_0.vhd" not in flat and "clk_wiz_0_clk_wiz.vhd" not in flat
    with open(WIZ) as f:
        assert "unisim" in f.read().lower()
