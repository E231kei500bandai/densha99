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


def test_sources_are_every_src_file_once():
    """Stage 5b: densha_top holds gpu_video, so every file in src/ and src/xilinx/ is
    read, each exactly once, the top last."""
    src = build_sources()
    assert all(os.path.exists(os.path.join(ROOT, p)) for p in src)
    have = set()
    for d in ("src", os.path.join("src", "xilinx")):
        have |= set(os.path.join(d, f).replace(os.sep, "/")
                    for f in os.listdir(os.path.join(ROOT, d)) if f.endswith(".vhd"))
    assert set(src) == have, sorted(set(src) ^ have)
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
    assert re.search(r"synth_design [^\n]*-keep_equivalent_registers", text)   # R66 item 8
    with open(os.path.join(ROOT, "scripts", "program.tcl")) as f:
        assert "vivado_out densha_top.bit" in f.read()


# ------------------------------------------------------------------ dry runs
STUBS = r"""
set ::fail_at [expr {[info exists ::env(FAIL_AT)] ? $::env(FAIL_AT) : ""}]
proc stubfail {name} { if {$::fail_at eq $name} { error "stub error in $name" } }
proc version {args} { stubfail version; return "2099.1" }
foreach c {read_vhdl read_xdc opt_design place_design phys_opt_design route_design
           write_checkpoint report_timing_summary report_utilization report_drc report_methodology
           report_io report_high_fanout_nets report_clock_utilization report_cdc report_datasheet
           check_timing close_design open_hw_manager connect_hw_server
           open_hw_target current_hw_device refresh_hw_device set_property program_hw_devices} {
    proc $c {args} "stubfail $c; return {}"
}
proc write_bitstream {args} { stubfail write_bitstream; puts STUB_BITSTREAM_WRITTEN; return {} }
# synth_design: the probe's MODE=n generic; PROBE_STUB picks how this "Vivado" behaves
set ::probe_stub [expr {[info exists ::env(PROBE_STUB)] ? $::env(PROBE_STUB) : "asserts"}]
proc synth_design {args} {
    stubfail synth_design
    set i [lsearch $args -generic]
    if {$i < 0} { return {} }
    regexp {MODE=(\d)} [lindex $args [expr {$i + 1}]] -> mode
    set texts {1 PROBE_CONCURRENT_ASSERT 2 PROBE_FUNCTION_ASSERT 3 PROBE_WHILE_ASSERT}
    switch -- $::probe_stub {
        asserts {
            if {$mode == 0} { return {} }
            set f [open vivado.log a]
            puts $f "ERROR: \[Synth 8-63\] RTL assertion: \"[dict get $texts $mode]: mode $mode fails here\""
            close $f
            error "synth_design failed"
        }
        ignores { return {} }
        other   { error "ERROR: \[Common 17-345\] A valid license was not found" }
        zero_fails { if {$mode == 0} { error "ERROR: \[Synth 8-439\] module not found" }; return {} }
    }
}
proc get_cells {args} { stubfail get_cells;
    set f [lindex $args end]
    if {[string match *MMCME2* $f]} { return mmcm0 }
    if {[string match *ASYNC_REG* $f]} { set l {}; for {set i 0} {$i < 38} {incr i} { lappend l ff_a$i }; return $l }
    if {[string match *OBUF* $f]} { return $::last_port_buf }
    if {[lsearch $args -of_objects] >= 0} { return ff_iob }
    if {[string match *LD* $f]} { return {} }
    return {c1 c2 c3}
}
proc get_nets {args} { stubfail get_nets; set o [lindex $args end]; set ::last_port_buf [expr {$o eq "AUD_PWM" ? "obuft0" : "obuf0"}]; return net0 }
proc get_pins {args} { stubfail get_pins; return pin0 }
proc get_clocks {args} { stubfail get_clocks; return clk0 }
proc get_files {args} { stubfail get_files; return file0 }
proc get_ports {args} { stubfail get_ports;
    set p [lindex $args end]
    if {[string match *SW* $p]} { set l {}; for {set i 0} {$i < 18} {incr i} { lappend l in$i }; return $l }
    if {[string match *VGA* $p]} { set l {}; for {set i 0} {$i < 14} {incr i} { lappend l vga$i }; return $l }
    return $p
}
proc get_timing_paths {args} { stubfail get_timing_paths;
    if {[lsearch $args -slack_lesser_than] >= 0} { return {} }
    return {path0}
}
proc get_drc_violations {args} { stubfail get_drc_violations; return {} }
proc get_methodology_violations {args} { stubfail get_methodology_violations; return {m1 m2} }
proc get_hw_devices {args} { stubfail get_hw_devices; return xc7a100t_0 }
proc get_property {name obj} {
    stubfail get_property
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


def dry_run(tmp_path, script, fail_at="", **env_extra):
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
    env = dict(os.environ, FAIL_AT=fail_at, **env_extra)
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
                 "AUD_PWM driver  OBUFT", "VGA in IOB      14 of 14",
                 "VHDL-2008 files {0} of {0}".format(len(build_sources())),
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
def test_bitstream_is_written_before_any_report_or_summary():
    """R66 item 1: route, then the bitstream, then reports and the summary."""
    with open(BUILD) as f:
        text = f.read()
    def at(pat):
        return re.search(pat, text, re.M).start()
    bit = at(r'^run_step "bitstream"')
    assert at(r'^run_step "routing"') < bit
    for later in (r"^d99_report .*report_timing_summary", r"^d99_report .*report_drc",
                  r"DENSHA 99 BUILD SUMMARY", r"^d99_report .*post_route\.dcp"):
        assert at(later) > bit, later


REPORTS = ("write_checkpoint report_timing_summary report_utilization report_drc report_methodology "
           "report_io report_high_fanout_nets report_clock_utilization report_cdc report_datasheet "
           "check_timing").split()
QUERIES = ("version get_cells get_property get_timing_paths get_ports get_nets get_pins get_clocks "
           "get_files get_drc_violations get_methodology_violations").split()


@needs_tcl
@pytest.mark.parametrize("cmd", REPORTS + QUERIES)
def test_build_dry_run_survives_an_error_in_every_report_and_query(tmp_path, cmd):
    """R66 item 1: a report or summary query that errors (a Vivado version without that
    option, say) never stops the build, never loses the bitstream and never says PASS."""
    rc, out = dry_run(tmp_path, "build.tcl", cmd)
    assert rc == 0, out[-2500:]
    assert "STUB_BITSTREAM_WRITTEN" in out and "BUILD_DONE" in out
    assert "could not check" in out or "not written" in out, out[-2500:]
    assert "RESULT          PASS" not in out, out[-2500:]
    assert "FAILED AT" not in out
    for line in out.splitlines():           # no line both failed to check and passed
        assert not ("could not check" in line and line.rstrip().endswith("PASS")), line


@needs_tcl
def test_unfound_source_file_type_is_could_not_check_not_fail(tmp_path):
    rc, out = dry_run(tmp_path, "build.tcl", "get_files")
    line = [l for l in out.splitlines() if l.startswith("VHDL-2008")][0]
    assert "could not check" in line and "FAIL" not in line, line


PROC_RE = re.compile(r"^\s*proc\s+(\S+)", re.M)


def our_procs():
    out = {}
    for name in ("build.tcl", "build_probe.tcl", "program.tcl"):
        with open(os.path.join(ROOT, "scripts", name)) as f:
            for p in PROC_RE.findall(f.read()):
                out[p] = name
    return out


def test_proc_names_cannot_collide_with_vivado_or_tcl():
    """R66 item 5: Vivado has a command named step. Every proc of ours is run_step or
    starts d99_, a prefix no Vivado or Tcl command uses."""
    procs = our_procs()
    assert "step" not in procs
    bad = [p for p in procs if p != "run_step" and not p.startswith("d99_")]
    assert not bad, bad


@needs_tcl
def test_proc_names_are_not_tcl_commands():
    names = sorted(our_procs())
    p = subprocess.run([TCLSH], input="puts [info commands]\n", stdout=subprocess.PIPE,
                       universal_newlines=True)
    assert not set(names) & set(p.stdout.split())


@needs_tcl
def test_probe_counts_only_its_own_assert_text(tmp_path):
    rc, out = dry_run(tmp_path, "build_probe.tcl")
    assert rc == 0, out
    assert "PROBE MODE 0: synthesised" in out
    for m in (1, 2, 3):
        assert "PROBE MODE %d: assert stopped synthesis" % m in out, out


@needs_tcl
def test_probe_other_failure_is_could_not_check(tmp_path):
    rc, out = dry_run(tmp_path, "build_probe.tcl", PROBE_STUB="other")
    assert rc == 0, out
    for m in (1, 2, 3):
        assert "PROBE MODE %d: could not check" % m in out, out
    assert "assert stopped" not in out


@needs_tcl
def test_probe_ignored_asserts_say_so(tmp_path):
    rc, out = dry_run(tmp_path, "build_probe.tcl", PROBE_STUB="ignores")
    for m in (1, 2, 3):
        assert "PROBE MODE %d: synthesised" % m in out and "ASSERT IGNORED" in out, out


@needs_tcl
def test_probe_modes_mean_nothing_without_mode_0(tmp_path):
    rc, out = dry_run(tmp_path, "build_probe.tcl", PROBE_STUB="zero_fails")
    assert "mode 0 did not synthesise" in out and "modes 1 to 3 mean nothing" in out, out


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
