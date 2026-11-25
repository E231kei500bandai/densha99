"""Stage 5a: constraints/densha_top.xdc against the board's master XDC and the port
list of architecture §6 (ruling R63).

Drafted with generative AI (Claude Opus, Stage 5 coder session).

Every pin line must be the master XDC's own line for that port, uncommented, so a
swapped or mistyped pin (including LD16/LD17, which simulation cannot tell apart)
fails here. Every port of densha_top is constrained exactly once and nothing else is.
"""
import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
XDC = os.path.join(ROOT, "constraints", "densha_top.xdc")
MASTER = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(ROOT))),
                      "materials", "cpe487_project", "Nexys-A7-100T-Master.xdc")
TOP = os.path.join(ROOT, "src", "densha_top.vhd")


def bus(name, n):
    return ["{}[{}]".format(name, i) for i in range(n)]


# architecture §6, "densha_top - board pins"
PORTS = (["CLK100MHZ", "CPU_RESETN"] + bus("SW", 16) + ["BTNC", "BTNU"] + bus("LED", 16)
         + ["LED16_R", "LED17_R"] + bus("VGA_R", 4) + bus("VGA_G", 4) + bus("VGA_B", 4)
         + ["VGA_HS", "VGA_VS", "CA", "CB", "CC", "CD", "CE", "CF", "CG", "DP"] + bus("AN", 8)
         + ["AUD_PWM", "AUD_SD"])
INPUTS = ["CPU_RESETN"] + bus("SW", 16) + ["BTNC", "BTNU"]
VGA = bus("VGA_R", 4) + bus("VGA_G", 4) + bus("VGA_B", 4) + ["VGA_HS", "VGA_VS"]
OUTPUTS = [p for p in PORTS if p not in INPUTS and p != "CLK100MHZ"]

PIN_RX = re.compile(r"set_property\s+-dict\s+\{\s*PACKAGE_PIN\s+(\S+)\s+IOSTANDARD\s+(\S+)\s*\}"
                    r"\s+\[get_ports\s+\{\s*(\S+)\s*\}\s*\]")


def code_lines(path):
    with open(path) as f:
        return [l.split("#", 1)[0].strip() for l in f if l.split("#", 1)[0].strip()]


def master_pins():
    pins = {}
    with open(MASTER) as f:
        for l in f:
            m = PIN_RX.search(l)
            if m and l.lstrip().startswith("#set_property"):
                pins[m.group(3)] = (m.group(1), m.group(2))
    return pins


def our_pins():
    out = []
    for l in code_lines(XDC):
        m = PIN_RX.search(l)
        if m:
            out.append((m.group(3), m.group(1), m.group(2)))
    return out


def expand(spec):
    """Port names from a get_ports pattern list such as {SW[*] BTNC}."""
    names = []
    for tok in spec.replace("{", " ").replace("}", " ").split():
        if tok.endswith("[*]"):
            names += [p for p in PORTS if p.startswith(tok[:-3] + "[")]
        else:
            names.append(tok)
    return names


def ports_in(cmd_rx):
    names = []
    for l in code_lines(XDC):
        m = re.search(cmd_rx, l)
        if m:
            names += expand(m.group(1))
    return names


def test_master_has_every_port():
    m = master_pins()
    missing = [p for p in PORTS if p not in m]
    assert not missing, missing


def test_each_port_constrained_once_and_nothing_else():
    names = [n for n, _, _ in our_pins()]
    dup = sorted(set(n for n in names if names.count(n) > 1))
    assert not dup, "constrained twice: {}".format(dup)
    extra = sorted(set(names) - set(PORTS))
    missing = [p for p in PORTS if p not in names]
    assert not extra and not missing, "extra {} missing {}".format(extra, missing)


def test_every_pin_line_is_the_master_line():
    m = master_pins()
    bad = [(n, pin, std, m.get(n)) for n, pin, std in our_pins() if m.get(n) != (pin, std)]
    assert not bad, "{} differ from the master XDC; first: {}".format(len(bad), bad[:1])


def test_bank34_switches_are_1v8():
    std = dict((n, s) for n, _, s in our_pins())
    assert std["SW[8]"] == "LVCMOS18" and std["SW[9]"] == "LVCMOS18"
    assert sum(1 for s in std.values() if s == "LVCMOS18") == 2


def test_clock_constraint_is_the_masters():
    lines = code_lines(XDC)
    clk = [l for l in lines if l.startswith("create_clock")]
    assert clk == ["create_clock -add -name sys_clk_pin -period 10.00 -waveform {0 5} "
                   "[get_ports {CLK100MHZ}];"], clk


def test_async_inputs_and_slow_outputs_are_false_paths():
    frm = ports_in(r"set_false_path\s+-from\s+\[get_ports\s+(\{[^}]*\}|\S+)\]")
    to = ports_in(r"set_false_path\s+-to\s+\[get_ports\s+(\{[^}]*\}|\S+)\]")
    assert sorted(frm) == sorted(INPUTS), sorted(set(INPUTS) ^ set(frm))
    assert sorted(to) == sorted(OUTPUTS), sorted(set(OUTPUTS) ^ set(to))


def test_vga_outputs_packed_in_iob():
    iob = ports_in(r"set_property\s+IOB\s+TRUE\s+\[get_ports\s+(\{[^}]*\})\]")
    assert sorted(iob) == sorted(VGA), sorted(set(VGA) ^ set(iob))


def test_configuration_settings():
    text = "\n".join(code_lines(XDC))
    for want in ("set_property CFGBVS VCCO [current_design]",
                 "set_property CONFIG_VOLTAGE 3.3 [current_design]",
                 "set_property BITSTREAM.GENERAL.COMPRESS TRUE [current_design]"):
        assert want in text, want


def entity_ports(path):
    """Board port names of an entity, buses expanded, from its VHDL source."""
    with open(path) as f:
        src = f.read()
    # Stage 5b: a generic clause (G_3D, G_FLAT) may stand before the ports
    m = re.search(r"entity\s+densha_top\s+is\s+(?:generic\s*\(.*?\)\s*;\s*)?port\s*\((.*?)\)\s*;"
                  r"\s*end\s+entity", re.sub(r"--[^\n]*", "", src), re.S | re.I)
    assert m, "no densha_top entity"
    names = []
    for decl in m.group(1).split(";"):
        decl = re.sub(r"--[^\n]*", "", decl).strip()
        if not decl:
            continue
        ids, typ = decl.split(":", 1)
        r = re.search(r"\((\d+)\s+downto\s+(\d+)\)", typ)
        for n in [x.strip() for x in ids.split(",")]:
            if r:
                names += ["{}[{}]".format(n, i) for i in range(int(r.group(2)), int(r.group(1)) + 1)]
            else:
                names.append(n)
    return names


def test_top_entity_ports_are_the_constrained_ports():
    if not os.path.exists(TOP):
        pytest.skip("src/densha_top.vhd not written yet (M2)")
    got = entity_ports(TOP)
    assert sorted(got) == sorted(PORTS), sorted(set(got) ^ set(PORTS))
