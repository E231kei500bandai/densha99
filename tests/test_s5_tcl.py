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
import sys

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
        text = f.read()
    assert "vivado_out" in text and "vivado_out_flat" in text and "densha_top.bit" in text


# ------------------------------------------------------------------ dry runs
STUBS = r"""
set ::fail_at [expr {[info exists ::env(FAIL_AT)] ? $::env(FAIL_AT) : ""}]
proc stubfail {name} { if {[lsearch -exact $::fail_at $name] >= 0} { error "stub error in $name" } }
# a report or checkpoint stub leaves its file, as Vivado would (-file <path>, or the last word)
proc stub_touch {args} {
    set i [lsearch -exact $args -file]
    set p [expr {$i >= 0 ? [lindex $args [expr {$i + 1}]] : [lindex $args end]}]
    if {$p ne "" && [file isdirectory [file dirname $p]]} { close [open $p w] }
}
proc version {args} { stubfail version; return "2099.1" }
foreach c {read_vhdl read_xdc opt_design place_design phys_opt_design route_design
           close_design open_hw_manager connect_hw_server
           open_hw_target current_hw_device refresh_hw_device set_property program_hw_devices} {
    proc $c {args} "stubfail $c; return {}"
}
foreach c {write_checkpoint report_timing_summary report_utilization report_drc report_methodology
           report_io report_high_fanout_nets report_clock_utilization report_cdc report_datasheet
           check_timing report_route_status} {
    proc $c {args} "stubfail $c; stub_touch {*}\$args; return {}"
}
# phys_opt_design_post names the second call (the post-route pass) so it can fail alone
set ::stub_physopt 0
proc phys_opt_design {args} {
    stubfail phys_opt_design
    if {[incr ::stub_physopt] >= 2} { stubfail phys_opt_design_post }
    return {}
}
# each bitstream written is a file holding its number: "bitstream 1", "bitstream 2", ...
set ::stub_bits 0
proc write_bitstream {args} {
    stubfail write_bitstream
    puts STUB_BITSTREAM_WRITTEN
    set p [lindex $args end]
    incr ::stub_bits
    foreach f [list $p [file rootname $p].bin] {
        if {[file isdirectory [file dirname $f]]} { set h [open $f w]; puts $h "bitstream $::stub_bits"; close $h }
    }
    return {}
}
# synth_design: the probe's MODE=n generic; PROBE_STUB picks how this "Vivado" behaves
set ::probe_stub [expr {[info exists ::env(PROBE_STUB)] ? $::env(PROBE_STUB) : "asserts"}]
proc synth_design {args} {
    stubfail synth_design
    # Stage 5b: what synthesis writes to the log (STUB_LOG), as Vivado would during the run
    if {[info exists ::env(STUB_LOG)] && [info exists ::env(D99_VIVADO_LOG)]} {
        set f [open $::env(D99_VIVADO_LOG) a]; puts -nonewline $f $::env(STUB_LOG); close $f
    }
    set i [lsearch $args -generic]
    if {$i < 0} { set ::last_generic ""; return {} }
    set ::last_generic [lindex $args [expr {$i + 1}]]
    puts "STUB_SYNTH_GENERIC $::last_generic"
    if {![regexp {MODE=(\d)} [lindex $args [expr {$i + 1}]] -> mode]} { return {} }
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
# Stage 5b: a built design as the table says; STUB_PICTURE 3d (default) or flat is what
# was really built (a Vivado that ignored -generic G_3D=false builds 3d)
set ::stub_pic [expr {[info exists ::env(STUB_PICTURE)] ? $::env(STUB_PICTURE) : "3d"}]
source [file join [pwd] scripts synth_gpu_expect.tcl]
proc stub_n {n} { set l {}; for {set i 0} {$i < $n} {incr i} { lappend l x$i }; return $l }
set ::last_generic ""
# the probe's boolean generic: PROBE_BOOL_STUB taken (default) or ignores
proc get_cells {args} { stubfail get_cells;
    set f [lindex $args end]
    set is3d [expr {$::stub_pic eq "3d"}]
    if {[string match *probe_*_q* $f]} {
        # PROBE_BOOL_STUB: taken (both spellings), ignores (neither), alt_only (only 1'b0)
        set how [expr {[info exists ::env(PROBE_BOOL_STUB)] ? $::env(PROBE_BOOL_STUB) : "taken"}]
        set took [expr {($how eq "taken" && [string match *G_B=false* $::last_generic])
                        || ($how ne "ignores" && [string match *G_B=1'b0* $::last_generic])}]
        set val [expr {$took ? "false" : "true"}]
        return [expr {[string match *probe_${val}_q* $f] ? "cell0" : ""}]
    }
    if {[regexp {ORIG_REF_NAME == (\w+)} $f -> ent]} {
        if {!$is3d || [info exists ::env(STUB_NO_ENGINE_NAMES)]} { return {} }
        return [list u_render/gen_3d/i_$ent]
    }
    if {[regexp {NAME =~ u_render/gen_3d/i_(\w+)/\*} $f -> ent]} {
        if {[string match *RAMB36* $f]} {
            # STUB_MEM_OFF: one engine memory built one RAMB36 short
            set off [expr {[info exists ::env(STUB_MEM_OFF)] && $ent eq "gpu_mem_fb" ? 1 : 0}]
            return [stub_n [expr {[dict get $::GPU_MEM_EXPECT $ent] / 2 - $off}]]
        }
        if {[string match *RAMB18* $f]} { return [stub_n [expr {[dict get $::GPU_MEM_EXPECT $ent] % 2}]] }
        if {[string match *DSP48E1* $f]} { return [stub_n [dict get $::GPU_DSP_UNIT $ent]] }
        return {}
    }
    if {[string match *RAMB36* $f]} { return [stub_n [expr {$is3d ? 126 : 0}]] }
    if {[string match *RAMB18* $f]} { return {} }
    if {[string match *DSP48E1* $f]} {
        if {[string match *u_phys* $f]} { return {} }
        set flat_dsp [expr {[info exists ::env(STUB_FLAT_DSP)] ? $::env(STUB_FLAT_DSP) : 2}]
        return [stub_n [expr {$is3d ? $::GPU_DSP_EXPECT : $flat_dsp}]]
    }
    if {[string match *RAM32* $f]} {
        if {[info exists ::env(STUB_LUTRAM)]} { return [stub_n $::env(STUB_LUTRAM)] }
        return [stub_n [expr {$is3d ? 1837 : 0}]]
    }
    if {[string match *MMCME2* $f]} { return mmcm0 }
    if {[string match *ASYNC_REG* $f]} { set l {}; for {set i 0} {$i < 38} {incr i} { lappend l ff_a$i }; return $l }
    if {[string match *OBUF* $f]} { return $::last_port_buf }
    if {[lsearch $args -of_objects] >= 0} { return ff_iob }
    if {[string match *LD* $f]} { return {} }
    return {c1 c2 c3}
}
proc get_nets {args} { stubfail get_nets; set o [lindex $args end];
    # the routed-status check: STUB_UNROUTED nets left unrouted (default none)
    if {[string match *ROUTE_STATUS* $o]} {
        return [stub_n [expr {[info exists ::env(STUB_UNROUTED)] ? $::env(STUB_UNROUTED) : 0}]]
    }
    set ::last_port_buf [expr {$o eq "AUD_PWM" ? "obuft0" : "obuf0"}]; return net0 }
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
        SLACK { return [expr {[info exists ::env(STUB_SLACK)] ? $::env(STUB_SLACK) : 0.512}] }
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
    drv.write_text("set argv {{{}}}\nsource {}\nsource {}\n".format(
        env_extra.pop("ARGV", ""), stub, os.path.join(tmp, "scripts", script)))
    log = tmp_path / "vivado.log"
    if not log.exists():
        log.write_text("")
    if "LOG_TEXT" in env_extra:
        env_extra["STUB_LOG"] = env_extra.pop("LOG_TEXT")
    env = dict(os.environ, FAIL_AT=fail_at, D99_VIVADO_LOG=str(log), **env_extra)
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
    assert at(r'^\s*run_step "routing"') < bit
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


# ------------------------------------------------------------------ Stage 5b (ruling R73)
@needs_tcl
def test_build_dry_run_3d_summary_lines(tmp_path):
    rc, out = dry_run(tmp_path, "build.tcl")
    assert rc == 0, out[-2000:]
    for want in ("=== picture: 3d (G_3D true) ===",
                 "Picture         3D (G_3D true): renderer block RAM 126",
                 "Block RAM       126 of 135 RAMB36", "renderer 126, table 126  PASS",
                 "Engine memories", "Engine DSPs", "gpu_setup 14/14",
                 "LUT-RAM         1837 primitives (table 1837",
                 "Synthesis log   memory in registers 0 (engine memories 0), latch messages 0  PASS",
                 "Removed logic   0 messages", "Shipped generics", "not at their defaults: none  PASS",
                 "Bitstream       vivado_out/densha_top.bit (and densha_top.bin): the routed design",
                 "RESULT          PASS"):
        assert want in out, (want, out[-4000:])
    assert "synth_design -generic" not in out


@needs_tcl
def test_build_dry_run_flat(tmp_path):
    rc, out = dry_run(tmp_path, "build.tcl", ARGV="flat", STUB_PICTURE="flat")
    assert rc == 0, out[-2000:]
    for want in ("=== picture: flat (G_3D false) ===", "Picture         flat fallback (G_3D false)",
                 "renderer 0, table 0  PASS", "this is the FLAT fallback picture", "RESULT          PASS"):
        assert want in out, (want, out[-4000:])
    assert "Engine memories" not in out


@needs_tcl
def test_flat_build_that_came_out_3d_fails_the_picture_line(tmp_path):
    """R73: a boolean -generic this Vivado did not take shows as the wrong build."""
    rc, out = dry_run(tmp_path, "build.tcl", ARGV="flat", STUB_PICTURE="3d")
    assert rc == 0
    line = [l for l in out.splitlines() if l.startswith("Picture")][0]
    assert line.endswith("FAIL"), line
    assert "RESULT          FAIL (first failing line: picture is not the flat build" in out


def test_flat_synthesis_passes_the_generic():
    with open(BUILD) as f:
        text = f.read()
    assert '[list -generic $flat_value]' in text and '"G_3D=1\'b0" : "G_3D=false"' in text
    assert re.search(r"synth_design -top \$top [^\n]*\{\*\}\$synth_generic", text)


@needs_tcl
def test_unfound_engine_instances_are_could_not_check_not_fail(tmp_path):
    """R73: ORIG_REF_NAME is from memory; a name-matching miss never fails the build."""
    rc, out = dry_run(tmp_path, "build.tcl", STUB_NO_ENGINE_NAMES="1")
    assert rc == 0
    for key in ("Engine memories", "Engine DSPs"):
        line = [l for l in out.splitlines() if l.startswith(key)][0]
        assert "could not check" in line and "FAIL" not in line, line
    assert "RESULT          INCOMPLETE" in out


@needs_tcl
def test_memory_in_registers_in_the_log_fails_and_removed_logic_is_named(tmp_path):
    log = ("INFO: something\n"
           "WARNING: [Synth 8-3332] Sequential element (u_render/a_reg[3]) is unused and will be removed from module x.\n"
           "WARNING: [Synth 8-6014] Unused sequential element b_reg was removed.  [y.vhd:3]\n"
           "WARNING: [Synth 8-5858] RAM cache_reg from Abstract Data Type (record/struct) for this pattern/configuration is not supported. This will most likely be implemented in registers\n")
    rc, out = dry_run(tmp_path, "build.tcl", LOG_TEXT=log)
    assert rc == 0
    assert "Synthesis log   memory in registers 1 (engine memories 1), latch messages 0  FAIL" in out, out[-3000:]
    assert "Removed logic   2 messages" in out and "u_render/a_reg[3], b_reg" in out
    assert "RESULT          FAIL (first failing line: synthesis log" in out


def test_post_route_pass_keeps_the_routed_bitstream():
    """R73 c: the routed bitstream is copied to densha_top_route.bit before the pass, put
    back if the pass fails, and the summary says which one densha_top.bit is."""
    with open(BUILD) as f:
        text = f.read()
    i = text.index("phys_opt_design -directive AggressiveExplore\n        write_bitstream")
    assert text.index("densha_top_route.bit") < i
    assert "catch { file copy -force $keep $bit }" in text
    assert "$wns_route < 0" in text and "$bit_note" in text
    assert text.index('run_step "bitstream"') < i


def test_build_expect_is_generated_and_current():
    import subprocess as sp
    r = sp.run([sys.executable, os.path.join(ROOT, "tools", "s5b_expect.py"), "--check"],
               stdout=sp.PIPE, stderr=sp.STDOUT, universal_newlines=True)
    assert r.returncode == 0, r.stdout
    with open(os.path.join(ROOT, "scripts", "build_expect.tcl")) as f:
        assert "set BUILD_RAMB36_3D 126" in f.read()


@needs_tcl
def test_probe_boolean_generic_taken(tmp_path):
    rc, out = dry_run(tmp_path, "build_probe.tcl")
    assert rc == 0
    assert "PROBE BOOL: -generic G_B=false taken (default true, given false)  PASS" in out, out[-2000:]


@needs_tcl
def test_probe_boolean_generic_ignored_says_so(tmp_path):
    rc, out = dry_run(tmp_path, "build_probe.tcl", PROBE_BOOL_STUB="ignores")
    assert rc == 0
    assert "BOOL GENERIC IGNORED" in out and "BOOL: -generic G_B=false taken" not in out


def test_probe_bool_entity_names_its_registers():
    with open(os.path.join(ROOT, "scripts", "probe", "probe_bool.vhd")) as f:
        text = f.read()
    assert "probe_true_q" in text and "probe_false_q" in text and "G_B : boolean := true" in text


# ------------------------------------------------------------------ Stage 5b M6 (ruling R76)
REG_FILE = ("WARNING: [Synth 8-5858] RAM f_g_reg from Abstract Data Type (record/struct) for this "
            "pattern/configuration is not supported. This will most likely be implemented in registers\n")


def line_of(out, key):
    return [l for l in out.splitlines() if l.startswith(key)][0]


@needs_tcl
def test_register_file_outside_the_engine_is_warn_not_fail(tmp_path):
    """R76 (1): densha_render's six-entry slot array f_g is meant to be registers. A
    memory-in-registers message that names no engine memory, with the engine's memory
    and LUT-RAM counts as the table, is WARN with the line printed; the build passes."""
    rc, out = dry_run(tmp_path, "build.tcl", LOG_TEXT=REG_FILE)
    assert rc == 0
    line = line_of(out, "Synthesis log")
    assert "memory in registers 1 (engine memories 0)" in line and line.endswith("WARN"), line
    assert "   WARNING: [Synth 8-5858] RAM f_g_reg" in out
    assert "RESULT          PASS (WARN, worth a look: synthesis log)" in out, out[-1500:]


@needs_tcl
@pytest.mark.parametrize("name", ["u_render/gen_3d/u_core/u_fb/u_c0/mem_reg", "cache_reg", "fla_reg",
                                  "q_reg", "gpu_mem_texe"])
def test_memory_in_registers_naming_an_engine_memory_fails(tmp_path, name):
    log = "WARNING: [Synth 8-4767] Trying to implement RAM '{}' in registers. Block RAM or DRAM implementation is not possible\n".format(name)
    rc, out = dry_run(tmp_path, "build.tcl", LOG_TEXT=log)
    assert rc == 0
    line = line_of(out, "Synthesis log")
    assert "(engine memories 1)" in line and line.endswith("FAIL"), line
    assert "RESULT          FAIL (first failing line: synthesis log" in out


@needs_tcl
@pytest.mark.parametrize("env", [{"STUB_LUTRAM": "100"}, {"STUB_MEM_OFF": "1"}])
def test_memory_in_registers_with_the_engine_counts_off_fails(tmp_path, env):
    """R76 (1): the same harmless-looking message is FAIL when the engine's memory or
    LUT-RAM count line is also off (a memory that went to registers under another name)."""
    rc, out = dry_run(tmp_path, "build.tcl", LOG_TEXT=REG_FILE, **env)
    assert rc == 0
    line = line_of(out, "Synthesis log")
    assert "(engine memories 0)" in line and line.endswith("FAIL"), line
    assert "RESULT          FAIL" in out


def test_no_other_signal_shares_an_engine_memory_name():
    """The names the log rule treats as engine memories (mem, cache, fla, q) are array
    signals only in the engine; anything else of that name is not an array."""
    for f in sorted(os.listdir(os.path.join(ROOT, "src"))):
        if not f.endswith(".vhd") or f.startswith("gpu_"):
            continue
        with open(os.path.join(ROOT, "src", f)) as fh:
            text = re.sub(r"--[^\n]*", "", fh.read())
        for m in re.finditer(r"^\s*signal\s+([\w\s,]+):\s*(\w+)", text, re.M | re.I):
            names = [n.strip().lower() for n in m.group(1).split(",")]
            if set(names) & {"mem", "cache", "fla", "q"}:
                assert m.group(2).lower() in ("std_logic_vector", "std_logic", "unsigned", "signed"), (f, m.group(0))


@needs_tcl
def test_flat_build_writes_to_its_own_folder(tmp_path):
    """R76 (2e): the flat build cannot replace the 3D bitstream or summary."""
    out3d = tmp_path / "vivado_out"
    rc, out = dry_run(tmp_path, "build.tcl")
    assert rc == 0
    bit3d = (out3d / "densha_top.bit").read_text()
    sum3d = (out3d / "summary.txt").read_text()
    rc, out = dry_run(tmp_path, "build.tcl", ARGV="flat", STUB_PICTURE="flat")
    assert rc == 0, out[-2000:]
    flat = tmp_path / "vivado_out_flat"
    assert (flat / "densha_top.bit").exists() and (flat / "summary.txt").exists()
    assert (flat / "timing_summary.rpt").exists()
    assert (out3d / "densha_top.bit").read_text() == bit3d
    assert (out3d / "summary.txt").read_text() == sum3d
    assert "BITSTREAM_OK: vivado_out_flat/densha_top.bit" in out
    assert "Bitstream       vivado_out_flat/densha_top.bit" in out
    assert "BUILD_DONE: summary in vivado_out_flat/summary.txt" in out
    assert "zip vivado_out_flat/" in out and "vivado_out/" not in out


@needs_tcl
def test_program_loads_the_bitstream_it_is_asked_for(tmp_path):
    """R76 (2e): program.tcl loads vivado_out/ by default, vivado_out_flat/ with
    -tclargs flat, and prints which bitstream it programmed."""
    for d in ("vivado_out", "vivado_out_flat"):
        os.makedirs(os.path.join(str(tmp_path), d))
    open(os.path.join(str(tmp_path), "vivado_out", "densha_top.bit"), "w").close()
    rc, out = dry_run(tmp_path, "program.tcl")
    assert rc == 0 and "PROGRAM_OK" in out
    assert "PROGRAMMED: the 3D picture, vivado_out/densha_top.bit" in out, out
    rc, out = dry_run(tmp_path, "program.tcl", ARGV="flat")
    assert rc == 1 and "PROGRAM FAILED AT: finding the bitstream" in out, out
    assert "scripts/build.tcl -tclargs flat" in out and "PROGRAMMED" not in out
    open(os.path.join(str(tmp_path), "vivado_out_flat", "densha_top.bit"), "w").close()
    rc, out = dry_run(tmp_path, "program.tcl", ARGV="flat")
    assert rc == 0 and "PROGRAMMED: the FLAT fallback picture, vivado_out_flat/densha_top.bit" in out, out


FAIL_REPORTS = ["fail_drc.rpt", "fail_utilization.rpt", "fail_timing_summary.rpt", "fail.dcp"]


@needs_tcl
@pytest.mark.parametrize("cmd,step,route", [("place_design", "placement", False),
                                            ("route_design", "routing", True),
                                            ("write_bitstream", "bitstream", True)])
def test_late_failure_leaves_reports_and_names_them(tmp_path, cmd, step, route):
    """R76 (3): a step that fails after synthesis writes what reports it can before the
    script exits, and the message names them."""
    rc, out = dry_run(tmp_path, "build.tcl", cmd)
    assert rc == 1 and "FAILED AT: " + step in out, out[-1500:]
    want = FAIL_REPORTS + (["fail_route_status.rpt"] if route else [])
    line = line_of(out, "Reports written before stopping")
    for f in want:
        assert f in line, (f, line)
        assert (tmp_path / "vivado_out" / f).exists(), f
    assert ("fail_route_status.rpt" in line) == route
    text = (tmp_path / "vivado_out" / "summary.txt").read_text()
    assert "FAILED AT: " + step in text and "Reports written before stopping" in text


@needs_tcl
def test_a_report_that_fails_while_stopping_is_named_and_the_rest_are_written(tmp_path):
    rc, out = dry_run(tmp_path, "build.tcl", "place_design report_drc")
    assert rc == 1 and "FAILED AT: placement" in out
    assert "fail_drc.rpt" not in line_of(out, "Reports written before stopping")
    assert "fail_drc.rpt" in line_of(out, "Reports not written")
    assert (tmp_path / "vivado_out" / "fail.dcp").exists()


@needs_tcl
def test_early_failure_attempts_no_reports(tmp_path):
    rc, out = dry_run(tmp_path, "build.tcl", "synth_design")
    assert rc == 1 and "FAILED AT: synthesis" in out
    assert "Reports written before stopping" not in out
    assert not (tmp_path / "vivado_out" / "fail.dcp").exists()


@needs_tcl
def test_unrouted_nets_stop_at_routing_with_the_count(tmp_path):
    """R76 (3): route_design can finish with nets unrouted without erroring; the build
    stops at routing with the count instead of at write_bitstream's DRC."""
    rc, out = dry_run(tmp_path, "build.tcl", STUB_UNROUTED="7")
    assert rc == 1 and "FAILED AT: routing" in out, out[-1500:]
    assert "7 nets" in out and "congestion" in out
    assert "STUB_BITSTREAM_WRITTEN" not in out
    assert "fail_route_status.rpt" in line_of(out, "Reports written before stopping")


@needs_tcl
def test_flat_picture_needs_the_renderers_two_dsps(tmp_path):
    """R76 (5): 0 block RAM under u_render passes only with positive evidence that the
    name filter finds the renderer: its two DSPs. A filter that silently matched nothing
    (0 block RAM, 0 DSP) is could not check, never PASS."""
    rc, out = dry_run(tmp_path, "build.tcl", ARGV="flat", STUB_PICTURE="flat", STUB_FLAT_DSP="0")
    assert rc == 0
    line = line_of(out, "Picture")
    assert "could not check" in line and not line.endswith("PASS"), line
    assert "RESULT          INCOMPLETE" in out
    rc, out = dry_run(tmp_path, "build.tcl", ARGV="flat", STUB_PICTURE="flat")
    assert "renderer block RAM 0, want 0; renderer DSP 2, want 2  PASS" in line_of(out, "Picture")


@needs_tcl
def test_flat_alt_passes_the_second_spelling(tmp_path):
    """R76 (6): -tclargs flat alt gives the boolean as 1'b0 (both spellings from memory;
    the probe says which this Vivado takes)."""
    rc, out = dry_run(tmp_path, "build.tcl", ARGV="flat alt", STUB_PICTURE="flat")
    assert rc == 0 and "STUB_SYNTH_GENERIC G_3D=1'b0" in out, out[:600]
    rc, out = dry_run(tmp_path, "build.tcl", ARGV="flat", STUB_PICTURE="flat")
    assert "STUB_SYNTH_GENERIC G_3D=false" in out


@needs_tcl
def test_probe_reports_the_second_spelling(tmp_path):
    rc, out = dry_run(tmp_path, "build_probe.tcl")
    assert "PROBE BOOL ALT: -generic G_B=1'b0 taken" in out and "PASS" in line_of(out, "PROBE BOOL ALT")
    rc, out = dry_run(tmp_path, "build_probe.tcl", PROBE_BOOL_STUB="alt_only")
    assert "BOOL GENERIC IGNORED" in line_of(out, "PROBE BOOL:")
    assert "PASS" in line_of(out, "PROBE BOOL ALT") and "-tclargs flat alt" in out
    rc, out = dry_run(tmp_path, "build_probe.tcl", PROBE_BOOL_STUB="ignores")
    assert "BOOL GENERIC IGNORED" in line_of(out, "PROBE BOOL ALT")
    assert "do not run the flat build" in out


@needs_tcl
def test_version_line_is_printed_when_the_zip_carries_one(tmp_path):
    (tmp_path / "VERSION.txt").write_text("Densha 99, commit abc123def456 (2026-11-30)\nmore\n")
    rc, out = dry_run(tmp_path, "build.tcl")
    assert rc == 0 and "Version         Densha 99, commit abc123def456 (2026-11-30)" in out
    os.remove(str(tmp_path / "VERSION.txt"))
    rc, out = dry_run(tmp_path, "build.tcl")
    assert rc == 0 and "Version         no VERSION.txt" in out and "RESULT          PASS" in out


@needs_tcl
def test_generic_map_with_a_test_value_fails_shipped_generics(tmp_path):
    """R76 (9): a generic map that sets a test-only generic to anything but the generic
    of the same name (G_STALL => 3, G_FLAT => true) is flagged."""
    tmp = str(tmp_path)
    shutil.copytree(os.path.join(ROOT, "scripts"), os.path.join(tmp, "scripts"))
    os.symlink(os.path.join(ROOT, "constraints"), os.path.join(tmp, "constraints"))
    shutil.copytree(os.path.join(ROOT, "src"), os.path.join(tmp, "src"))
    p = os.path.join(tmp, "src", "gpu_j_core.vhd")
    with open(p) as f:
        text = f.read()
    old = "G_LIMIT => G_LIMIT, G_STALL => G_STALL)"
    assert text.count(old) == 1
    with open(p, "w") as f:
        f.write(text.replace(old, "G_LIMIT => G_LIMIT, G_STALL => 3)"))
    rc, out = dry_run(tmp_path, "build.tcl")
    line = line_of(out, "Shipped generics")
    assert line.endswith("FAIL") and "gpu_j_core.vhd G_STALL => 3" in line, line
    with open(p, "w") as f:
        f.write(text)
    rc, out = dry_run(tmp_path, "build.tcl")
    assert line_of(out, "Shipped generics").endswith("PASS")


@needs_tcl
def test_negative_slack_keeps_both_bitstreams(tmp_path):
    """R73 c, the reviewer's experiment (R76): slack -0.3 after routing. The routed
    bitstream is kept as densha_top_route.bit, densha_top.bit is the second one, the
    Bitstream line names it, RESULT is FAIL (setup timing) and the script exits 0."""
    rc, out = dry_run(tmp_path, "build.tcl", STUB_SLACK="-0.3")
    assert rc == 0, out[-2000:]
    vo = tmp_path / "vivado_out"
    assert (vo / "densha_top_route.bit").read_text() == "bitstream 1\n"
    assert (vo / "densha_top.bit").read_text() == "bitstream 2\n"
    assert (vo / "densha_top_route.bin").read_text() == "bitstream 1\n"
    line = line_of(out, "Bitstream")
    assert "after the post-route phys_opt pass" in line and "densha_top_route.bit" in line, line
    assert "RESULT          FAIL (first failing line: setup timing" in out


@needs_tcl
def test_negative_slack_pass_that_fails_puts_the_routed_bitstream_back(tmp_path):
    rc, out = dry_run(tmp_path, "build.tcl", "phys_opt_design_post", STUB_SLACK="-0.3")
    assert rc == 0, out[-2000:]
    vo = tmp_path / "vivado_out"
    assert (vo / "densha_top.bit").read_text() == "bitstream 1\n"
    assert "the post-route pass failed" in line_of(out, "Bitstream")


# ------------------------------------------------------------------ Stage 5b M7
@needs_tcl
@pytest.mark.parametrize("argv", ["flat", "flat alt"])
def test_flat_dry_run_without_a_failure_passes(tmp_path, argv):
    """The control of the sweep below: with nothing failing the same run says PASS, so
    "no RESULT PASS" there is the injected failure's doing."""
    rc, out = dry_run(tmp_path, "build.tcl", ARGV=argv, STUB_PICTURE="flat")
    assert rc == 0 and "RESULT          PASS" in out and "could not check (" not in out, out[-2500:]


@needs_tcl
@pytest.mark.parametrize("argv", ["flat", "flat alt"])
@pytest.mark.parametrize("cmd", REPORTS + QUERIES)
def test_flat_dry_run_survives_an_error_in_every_report_and_query(tmp_path, cmd, argv):
    """R66 for the flat build: each report command and summary query failing in turn
    leaves the bitstream and summary in vivado_out_flat/, never says PASS, and no line
    both could not check and passed."""
    rc, out = dry_run(tmp_path, "build.tcl", cmd, ARGV=argv, STUB_PICTURE="flat")
    assert rc == 0, out[-2500:]
    flat = tmp_path / "vivado_out_flat"
    assert (flat / "densha_top.bit").read_text() == "bitstream 1\n"
    assert "BUILD_DONE: summary in vivado_out_flat/summary.txt" in out
    assert not (tmp_path / "vivado_out").exists()
    assert "could not check" in out or "not written" in out, out[-2500:]
    assert "FAILED AT" not in out
    for text in (out, (flat / "summary.txt").read_text()):
        assert "RESULT          INCOMPLETE" in text and "RESULT          PASS" not in text, text[-2500:]
        for line in text.splitlines():
            assert not ("could not check" in line and line.rstrip().endswith("PASS")), line
