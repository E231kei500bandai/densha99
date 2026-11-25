"""Stage 5a: the Vivado scripts, checked without Vivado (ruling R63).

Drafted with generative AI (Claude Opus, Stage 5 coder session).

Static checks of scripts/build.tcl (sources, order, VHDL-2008, the same files the
system simulation uses), and a dry run of build.tcl, build_probe.tcl and program.tcl
under the plain tclsh of this machine with every Vivado command replaced by a stub:
that proves the Tcl parses, every branch of the summary runs, a failing step prints
"FAILED AT: <step>" and exits 1, and a good run prints the summary and exits 0. It
proves nothing about Vivado itself; the first real run is Master's (docs/BUILD.md).
"""
import os
import re
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, "scripts", "build.tcl")
TCLSH = shutil.which("tclsh") or shutil.which("tclsh8.6")


def build_sources():
    with open(BUILD) as f:
        text = f.read()
    m = re.search(r"set sources \{(.*?)\}", text, re.S)
    return m.group(1).split()


def test_sources_exist_and_no_gpu_files_until_5b():
    src = build_sources()
    assert all(os.path.exists(os.path.join(ROOT, p)) for p in src)
    assert not [p for p in src if os.path.basename(p).startswith("gpu_")]
    assert src[-1] == "src/densha_top.vhd"
    assert len(set(src)) == len(src)


def units(path):
    """(packages and entities defined, work units used) of a VHDL file."""
    with open(path) as f:
        text = re.sub(r"--[^\n]*", "", f.read()).lower()
    defined = set(re.findall(r"^\s*(?:package|entity)\s+(\w+)\s+is", text, re.M))
    used = set(re.findall(r"use\s+work\.(\w+)\.", text)) | set(re.findall(r"entity\s+work\.(\w+)", text))
    comps = set(re.findall(r"^\s*component\s+(\w+)", text, re.M))
    return defined, used, comps


def test_dependency_order_and_every_component_has_its_file():
    seen = set()
    for p in build_sources():
        defined, used, comps = units(os.path.join(ROOT, p))
        missing = used - seen - defined
        assert not missing, "{} uses {} before it is read".format(p, sorted(missing))
        seen |= defined
    _, _, comps = units(os.path.join(ROOT, "src", "densha_top.vhd"))
    assert comps and comps <= seen, sorted(comps - seen)


def test_build_reads_what_the_system_simulation_simulates():
    """The same src/ files, except the clock: src/xilinx/ in Vivado, the stand-in in nvc."""
    with open(os.path.join(ROOT, "tests", "vhdl", "test_vhdl_s5_top.py")) as f:
        sim = re.search(r"FILES = \(\[os.path.join\(SRC, n\) for n in \((.*?)\)\]", f.read(), re.S)
    sim_src = set("src/" + n for n in re.findall(r'"([\w.]+\.vhd)"', sim.group(1)))
    build = set(p for p in build_sources() if not p.startswith("src/xilinx/"))
    assert build == sim_src, sorted(build ^ sim_src)


def test_every_read_is_vhdl2008_and_the_targets():
    with open(BUILD) as f:
        text = f.read()
    reads = re.findall(r"^\s*read_vhdl\b(.*)$", text, re.M)
    assert reads and all("-vhdl2008" in r for r in reads)
    assert "set part xc7a100tcsg324-1" in text and "set top  densha_top" in text
    assert "set xdc constraints/densha_top.xdc" in text
    assert "expr {2 * $n_in + 2}" in text          # ASYNC_REG count derived, not typed
    with open(os.path.join(ROOT, "scripts", "program.tcl")) as f:
        assert "vivado_out densha_top.bit" in f.read()


# ------------------------------------------------------------------ dry runs
STUBS = r"""
set ::fail_at [expr {[info exists ::env(FAIL_AT)] ? $::env(FAIL_AT) : ""}]
proc stubfail {name} { if {$::fail_at eq $name} { error "stub error in $name" } }
proc version {args} { return "2099.1" }
foreach c {read_vhdl read_xdc synth_design opt_design place_design phys_opt_design route_design
           write_checkpoint report_timing_summary report_utilization report_drc report_methodology
           report_io report_high_fanout_nets report_clock_utilization report_cdc report_datasheet
           check_timing write_bitstream close_design open_hw_manager connect_hw_server
           open_hw_target current_hw_device refresh_hw_device set_property program_hw_devices} {
    proc $c {args} "stubfail $c; return {}"
}
proc get_cells {args} {
    set f [lindex $args end]
    if {[string match *MMCME2* $f]} { return mmcm0 }
    if {[string match *ASYNC_REG* $f]} { set l {}; for {set i 0} {$i < 38} {incr i} { lappend l ff_a$i }; return $l }
    if {[string match *OBUF* $f]} { return $::last_port_buf }
    if {[lsearch $args -of_objects] >= 0} { return ff_iob }
    if {[string match *LD* $f]} { return {} }
    return {c1 c2 c3}
}
proc get_nets {args} { set o [lindex $args end]; set ::last_port_buf [expr {$o eq "AUD_PWM" ? "obuft0" : "obuf0"}]; return net0 }
proc get_pins {args} { return pin0 }
proc get_clocks {args} { return clk0 }
proc get_files {args} { return file0 }
proc get_ports {args} {
    set p [lindex $args end]
    if {[string match *SW* $p]} { set l {}; for {set i 0} {$i < 18} {incr i} { lappend l in$i }; return $l }
    if {[string match *VGA* $p]} { set l {}; for {set i 0} {$i < 14} {incr i} { lappend l vga$i }; return $l }
    return $p
}
proc get_timing_paths {args} {
    if {[lsearch $args -slack_lesser_than] >= 0} { return {} }
    return {path0}
}
proc get_drc_violations {args} { return {} }
proc get_methodology_violations {args} { return {m1 m2} }
proc get_hw_devices {args} { return xc7a100t_0 }
proc get_property {name obj} {
    switch -- $name {
        PERIOD { return 25.000 }
        SLACK { return 0.512 }
        REF_NAME {
            if {[string match ff* $obj]} { return FDRE }
            if {$obj eq "obuft0"} { return OBUFT }
            return OBUF
        }
        SITE { return OLOGIC_X0Y10 }
        FILE_TYPE { return "VHDL 2008" }
        DATAPATH_DELAY { return 5.5 }
        default { return a/b }
    }
}
"""


def dry_run(tmp_path, script, fail_at=""):
    """Run a script from a scratch copy of the project (scripts/ copied, src/, constraints/
    linked), so its vivado_out/ lands in tmp_path and never in the project."""
    tmp = str(tmp_path)
    if not os.path.isdir(os.path.join(tmp, "scripts")):
        shutil.copytree(os.path.join(ROOT, "scripts"), os.path.join(tmp, "scripts"))
        for d in ("src", "constraints"):
            os.symlink(os.path.join(ROOT, d), os.path.join(tmp, d))
    stub = tmp_path / "stubs.tcl"
    stub.write_text(STUBS)
    drv = tmp_path / "run.tcl"
    drv.write_text("source {}\nsource {}\n".format(stub, os.path.join(tmp, "scripts", script)))
    env = dict(os.environ, FAIL_AT=fail_at)
    p = subprocess.run([TCLSH, str(drv)], cwd=tmp, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True, env=env, timeout=60)
    return p.returncode, p.stdout


needs_tcl = pytest.mark.skipif(TCLSH is None, reason="no tclsh")


@needs_tcl
def test_build_dry_run_prints_a_passing_summary(tmp_path):
    rc, out = dry_run(tmp_path, "build.tcl")
    assert rc == 0, out[-2000:]
    for want in ("Pixel clock     25.000 ns = 40.000 MHz", "Setup timing    WNS 0.512",
                 "ASYNC_REG FFs   38, all plain flip-flops: 38 (want 2 x 18 inputs + 2 = 38)  PASS",
                 "AUD_PWM driver  OBUFT", "VGA in IOB      14 of 14", "VHDL-2008 files 14 of 14",
                 "RESULT          PASS", "BUILD_DONE"):
        assert want in out, (want, out[-3000:])
    assert "could not check (" not in out


@needs_tcl
@pytest.mark.parametrize("cmd,step", [("synth_design", "synthesis"), ("route_design", "routing"),
                                      ("write_bitstream", "bitstream"),
                                      ("read_vhdl", "reading sources")])
def test_build_dry_run_failure_says_where(tmp_path, cmd, step):
    rc, out = dry_run(tmp_path, "build.tcl", cmd)
    assert rc == 1
    assert "FAILED AT: " + step in out and "stub error in " + cmd in out, out[-1500:]


@needs_tcl
def test_probe_dry_run(tmp_path):
    rc, out = dry_run(tmp_path, "build_probe.tcl")
    assert rc == 0, out
    assert "PROBE MODE 0: synthesised" in out


@needs_tcl
def test_program_dry_run(tmp_path):
    rc, out = dry_run(tmp_path, "program.tcl")
    assert rc == 1 and "PROGRAM FAILED AT: finding the bitstream" in out, out
    os.makedirs(os.path.join(str(tmp_path), "vivado_out"))
    open(os.path.join(str(tmp_path), "vivado_out", "densha_top.bit"), "w").close()
    rc, out = dry_run(tmp_path, "program.tcl")
    assert rc == 0 and "PROGRAM_OK" in out, out
    rc, out = dry_run(tmp_path, "program.tcl", "open_hw_target")
    assert rc == 1 and "PROGRAM FAILED AT: finding the board" in out, out
