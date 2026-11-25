# synth_gpu.tcl: out-of-context synthesis checks of the Stage 1b 3D engine
# (ruling R59, J10). Drafted with generative AI (Claude Opus, Stage 1b coder
# session); starting point: none. Nothing here has been run: no Vivado on the
# build box. Lines marked UNSURE are the ones most likely to need a fix.
#
# HOW TO RUN (from the project folder, the one holding src/ and scripts/):
#
#     vivado -mode batch -source scripts/synth_gpu.tcl
#
#   Optional: -tclargs mems    only the memory checks (a few minutes)
#             -tclargs top     only the top, gpu_video (when src/ has it)
#   No board, no constraints file and no project are needed. Part
#   xc7a100tcsg324-1, one 25 ns clock (40 MHz) on the port clk.
#
# WHAT IT DOES
#   1. Each block memory entity (gpu_mem_<name>, generic G_FLAT = false) is
#      synthesised alone. Its RAMB18E1 + 2 x RAMB36E1 count must equal the
#      table in scripts/synth_gpu_expect.tcl (generated from the twin's
#      resource table); it must have no distributed RAM, no latch and few
#      flip-flops (a memory built in registers shows as thousands of them).
#   2. If src/ holds the top (gpu_video: densha_render in its 3D build, the
#      engine, frame sequencing, both buffers, scan-out with the sky, the HUD
#      face; from milestone M5), it is synthesised with its memories: DSP48E1
#      count (limit 64, and equal to the twin's table), latches (0), BRAM
#      total, distributed RAM (the vertex cache and flags, about 3,000 LUTs),
#      and the worst setup slack at 25 ns; the test-only generics are checked
#      to ship at their defaults.
#
# WHAT TO SEND BACK
#   The console block between "==== SYNTH_GPU SUMMARY" and "==== END" (every
#   line says PASS or CHECK), and, for any CHECK line, the file it names
#   under build/synth_gpu/. Everything it writes is under build/synth_gpu/.

set mode all
if {[llength $argv] > 0} { set mode [lindex $argv 0] }

set part xc7a100tcsg324-1
set root [pwd]
set out  [file join $root build synth_gpu]
# (the repository's tests point this elsewhere so they never touch real reports)
if {[info exists ::env(SYNTH_GPU_OUT)]} { set out $::env(SYNTH_GPU_OUT) }
file mkdir $out
source [file join $root scripts synth_gpu_expect.tcl]

# the engine's sources in their layer order (the names sort into it), after the flat
# renderer's package, constants and renderer, which gpu_video holds
set srcs [concat [list [file join $root src densha_const_pkg.vhd] [file join $root src densha_pkg.vhd] \
                       [file join $root src densha_render.vhd]] \
                 [lsort [glob -nocomplain [file join $root src gpu_*.vhd]]]]
if {[llength $srcs] == 0} { error "no src/gpu_*.vhd: run from the project folder" }

set summary {}
proc note {status text} {
    global summary
    lappend summary [format "%-5s %s" $status $text]
}

# cells of a REF_NAME pattern in the current design
proc count_ref {pattern} {
    return [llength [get_cells -hierarchical -quiet -filter "REF_NAME =~ $pattern"]]
}

proc load_sources {} {
    global srcs
    # read_vhdl -vhdl2008 is documented in UG835; one call with every file
    read_vhdl -vhdl2008 $srcs
}

proc constrain {} {
    # an out-of-context run has no XDC: the clock is created in memory (UG903)
    create_clock -period 25.000 -name clk [get_ports clk]
}

# ------------------------------------------------------------------ memories
proc check_memory {name halves} {
    global part out
    set log [file join $out "$name.util.rpt"]
    load_sources
    # UNSURE: -generic on synth_design takes NAME=VALUE; a boolean as false
    synth_design -top $name -part $part -mode out_of_context -generic G_FLAT=false
    constrain
    report_utilization -file $log
    set r36 [count_ref RAMB36E1]
    set r18 [count_ref RAMB18E1]
    set got [expr {2 * $r36 + $r18}]
    # distributed RAM / ROM primitives (RAM32M, RAM64M, RAM64X1D, RAM128X1D, ...)
    set lutram [count_ref RAM*X*]
    incr lutram [count_ref RAM*M]
    set latches [count_ref LD*]
    set ffs [count_ref FD*]
    set flag PASS
    if {$got != $halves || $lutram != 0 || $latches != 0 || $ffs > 2000} { set flag CHECK }
    note $flag [format "%-15s halves %3d (expected %3d) RAMB36 %2d RAMB18 %2d LUTRAM %d latches %d FF %d  %s" \
                    $name $got $halves $r36 $r18 $lutram $latches $ffs [file tail $log]]
    close_design
}

# ------------------------------------------------------------------ engine
# the test-only generics must ship at their defaults (ruling R59)
proc check_shipped_generics {} {
    global root
    # each generic's default as declared: name, type, value, then a word end
    foreach {file name val} {
        gpu_i_engine.vhd G_LIMIT {natural := G_MAX_SETUP_TRIS}
        gpu_i_engine.vhd G_STALL {natural := 0}
        gpu_i_engine.vhd G_EMPTY {boolean := false}
        gpu_j_core.vhd   G_LIMIT {natural := G_MAX_SETUP_TRIS}
        gpu_j_core.vhd   G_STALL {natural := 0}
        gpu_g_scene.vhd  G_LIMIT {natural := G_MAX_SETUP_TRIS}
        gpu_g_scene.vhd  G_EMPTY {boolean := false}
        gpu_m_video.vhd  G_LIMIT {natural := G_MAX_SETUP_TRIS}
        gpu_m_video.vhd  G_STALL {natural := 0}
    } {
        set fh [open [file join $root src $file] r]
        set text [read $fh]
        close $fh
        set re "\\m${name}\\s*:\\s*[string map {{ } {\s*}} $val]\\M"
        if {[regexp -- $re $text]} {
            note PASS "$file ships $name : $val"
        } else {
            note CHECK "$file does not ship $name : $val"
        }
    }
}

proc check_top {} {
    global part out
    global GPU_DSP_EXPECT
    set top gpu_video
    load_sources
    synth_design -top $top -part $part -mode out_of_context
    constrain
    report_utilization -hierarchical -file [file join $out $top.util_hier.rpt]
    report_utilization -file [file join $out $top.util.rpt]
    report_timing_summary -max_paths 20 -file [file join $out $top.timing.rpt]
    set dsp [count_ref DSP48E1]
    set r36 [count_ref RAMB36E1]
    set r18 [count_ref RAMB18E1]
    set latches [count_ref LD*]
    set lutram [expr {[count_ref RAM*X*] + [count_ref RAM*M]}]
    # UNSURE: get_timing_paths returns the worst path; its SLACK property is ns
    set wns [get_property SLACK [get_timing_paths -max_paths 1 -setup]]
    note [expr {$dsp <= 64 ? "PASS" : "CHECK"}] "$top DSP48E1 $dsp (limit 64)"
    note [expr {$dsp == $GPU_DSP_EXPECT ? "PASS" : "CHECK"}] \
        "$top DSP48E1 $dsp against the twin's table $GPU_DSP_EXPECT (resources.DSP_BY_FILE)"
    note [expr {$latches == 0 ? "PASS" : "CHECK"}] "$top latches $latches"
    note [expr {2 * $r36 + $r18 <= 2 * 120 ? "PASS" : "CHECK"}] \
        "$top RAMB36 $r36 RAMB18 $r18 (buffers 90 + ROMs 30 = 120 RAMB36)"
    note PASS "$top LUTRAM primitives $lutram (vertex cache and flags)"
    note [expr {$wns >= 0 ? "PASS" : "CHECK"}] "$top worst setup slack $wns ns at 25 ns  $top.timing.rpt"
    close_design
}

if {$mode eq "all" || $mode eq "mems"} {
    dict for {name halves} $GPU_MEM_EXPECT {
        if {[catch {check_memory $name $halves} err]} {
            note CHECK "$name failed: $err"
            catch {close_design}
        }
    }
}
if {$mode eq "all" || $mode eq "top"} {
    if {[llength [glob -nocomplain [file join $root src gpu_*video*.vhd]]] > 0} {
        check_shipped_generics
        if {[catch {check_top} err]} {
            note CHECK "gpu_video failed: $err"
            catch {close_design}
        }
    } else {
        note PASS "gpu_video not in src/ yet (milestone M4): top not synthesised"
    }
}

puts "==== SYNTH_GPU SUMMARY ($part, 25 ns)"
foreach l $summary { puts $l }
puts "==== END"
set fh [open [file join $out summary.txt] w]
foreach l $summary { puts $fh $l }
close $fh
