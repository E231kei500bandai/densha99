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
#      face), it is synthesised with its memories. Reported against the part:
#      LUT, FF, LUT-RAM, RAMB36/RAMB18, DSP48E1; DSP48E1 per unit against the
#      twin's table (a unit over its entry, or the total over the table or 64,
#      is CHECK); latches (0); LUT-RAM primitives near the table's (the vertex
#      cache and flags); the 5 worst setup paths at 25 ns with their start and
#      end points. The test-only generics are checked to ship at their defaults
#      (G_FLAT false everywhere).
#   3. Each run's messages in the Vivado log are searched for memory built in
#      registers (Synth 8-5858, 8-4767), latches (Synth 8-327) and logic removed
#      (Synth 8-3332, 8-6014); the first lines of each kind print as CHECK.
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
# The sources are read once. In the non-project flow they stay in memory across
# close_design (UG894); they are read again only if none are left (UNSURE), since
# reading them twice only adds "already added" warnings.
proc ensure_sources {} {
    if {[llength [get_files -quiet *.vhd]] == 0} { load_sources }
}

# the clock, created before synthesis from a one-line constraints file (UG903)
set xdc [file join $out clk.xdc]
set fh [open $xdc w]
puts $fh "create_clock -period 25.000 -name clk \[get_ports clk\]"
close $fh
proc constrain {} {
    global xdc
    read_xdc -mode out_of_context $xdc
}

# The messages of synthesis are in the Vivado log (vivado.log in the folder Vivado was
# started from, unless -log names another; UNSURE). Each run reads what was added
# to it since the run began and prints the first lines of each kind as CHECK.
set vlog [file join $root vivado.log]
if {[info exists ::env(SYNTH_GPU_LOG)]} { set vlog $::env(SYNTH_GPU_LOG) }
proc log_mark {} {
    global vlog
    if {[file exists $vlog]} { return [file size $vlog] }
    return 0
}
proc log_check {what from} {
    global vlog
    if {![file exists $vlog]} {
        note CHECK "$what: no Vivado log at $vlog (set SYNTH_GPU_LOG)"
        return
    }
    set fh [open $vlog r]
    seek $fh $from
    set text [read $fh]
    close $fh
    set found 0
    foreach {id kind} {
        {Synth 8-5858} {memory in registers}
        {Synth 8-4767} {memory in registers}
        {Synth 8-327}  {latch}
        {Synth 8-3332} {logic removed}
        {Synth 8-6014} {logic removed}
    } {
        set hits [lsearch -all -inline [split $text "\n"] "*\\\[$id\\\]*"]
        if {[llength $hits] > 0} {
            incr found
            note CHECK "$what: [llength $hits] x \[$id\] ($kind), first:"
            foreach l [lrange $hits 0 2] { note CHECK "    [string range $l 0 200]" }
        }
    }
    if {$found == 0} { note PASS "$what: no memory-in-registers, latch or logic-removed message" }
}

# ------------------------------------------------------------------ memories
proc check_memory {name halves} {
    global part out
    set log [file join $out "$name.util.rpt"]
    ensure_sources
    constrain
    set from [log_mark]
    # G_FLAT ships false (checked below): the block form
    synth_design -top $name -part $part -mode out_of_context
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
    log_check $name $from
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
        gpu_i_engine.vhd G_HEAD_SLOW {natural := 0}
        gpu_g_scene.vhd  G_HEAD_SLOW {natural := 0}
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
    # every G_FLAT (the simulation memory form) defaults to false
    set n 0
    set bad {}
    foreach f [lsort [glob -nocomplain [file join $root src gpu_*.vhd]]] {
        set fh [open $f r]
        set text [read $fh]
        close $fh
        foreach {m v} [regexp -all -inline {\mG_FLAT\s*:\s*boolean\s*:=\s*(\w+)} $text] {
            incr n
            if {$v ne "false"} { lappend bad [file tail $f] }
        }
    }
    if {$n > 0 && [llength $bad] == 0} {
        note PASS "every G_FLAT in src/gpu_*.vhd ships false ($n declarations)"
    } else {
        note CHECK "G_FLAT not false in: $bad ($n declarations)"
    }
}

# the cells of a REF_NAME pattern under hierarchical instance inst
proc count_in {inst pattern} {
    return [llength [get_cells -hierarchical -quiet -filter "NAME =~ $inst/* && REF_NAME =~ $pattern"]]
}

# XC7A100T totals (DS180): LUT 63,400, FF 126,800, LUT-RAM (SLICEM LUTs) 19,000,
# RAMB36 135, DSP48E1 240; a CHECK at more than 80 % of the LUT, FF or LUT-RAM total
# (routing), or more than the part's block RAM or DSPs (their own lines hold the table)
proc vs_part {what got total {limit 80.0}} {
    set pc [expr {100.0 * $got / $total}]
    note [expr {$pc <= $limit ? "PASS" : "CHECK"}] [format "gpu_video %-8s %6d of %6d (%.1f %%)" $what $got $total $pc]
}

proc check_top {} {
    global part out
    global GPU_DSP_EXPECT GPU_DSP_UNIT GPU_LUTRAM_EXPECT
    set top gpu_video
    ensure_sources
    constrain
    set from [log_mark]
    synth_design -top $top -part $part -mode out_of_context
    report_utilization -hierarchical -file [file join $out $top.util_hier.rpt]
    report_utilization -file [file join $out $top.util.rpt]
    report_timing_summary -max_paths 20 -file [file join $out $top.timing.rpt]
    set dsp [count_ref DSP48E1]
    set r36 [count_ref RAMB36E1]
    set r18 [count_ref RAMB18E1]
    set latches [count_ref LD*]
    set luts [count_ref LUT*]
    set ffs [count_ref FD*]
    set lutram [expr {[count_ref RAM*X*] + [count_ref RAM*M]}]
    vs_part LUT $luts 63400
    vs_part FF $ffs 126800
    vs_part LUT-RAM [expr {4 * $lutram}] 19000
    vs_part RAMB36eq [expr {$r36 + ($r18 + 1) / 2}] 135 100.0
    vs_part DSP48E1 $dsp 240 100.0
    note [expr {$dsp <= 64 && $dsp <= $GPU_DSP_EXPECT ? "PASS" : "CHECK"}] \
        "$top DSP48E1 $dsp (limit 64; the twin's table $GPU_DSP_EXPECT, resources.DSP_BY_FILE)"
    dict for {ent want} $GPU_DSP_UNIT {
        set got 0
        foreach inst [get_cells -hierarchical -quiet -filter "REF_NAME =~ ${ent}*"] {
            incr got [count_in $inst DSP48E1]
        }
        note [expr {$got <= $want ? "PASS" : "CHECK"}] "$top   $ent DSP48E1 $got (table $want)"
    }
    note [expr {$latches == 0 ? "PASS" : "CHECK"}] "$top latches $latches"
    note [expr {2 * $r36 + $r18 <= 2 * 120 ? "PASS" : "CHECK"}] \
        "$top RAMB36 $r36 RAMB18 $r18 (buffers 90 + ROMs 30 = 120 RAMB36)"
    # within -10 % .. +25 % of the table's RAM64M count (the fetch queue may add some)
    set lo [expr {$GPU_LUTRAM_EXPECT * 9 / 10}]
    set hi [expr {$GPU_LUTRAM_EXPECT * 5 / 4}]
    note [expr {$lutram >= $lo && $lutram <= $hi ? "PASS" : "CHECK"}] \
        "$top LUT-RAM primitives $lutram (table $GPU_LUTRAM_EXPECT: the vertex cache and flags)"
    set k 0
    foreach p [get_timing_paths -max_paths 5 -setup] {
        incr k
        set sl [get_property SLACK $p]
        note [expr {$sl ne "" && $sl >= 0 ? "PASS" : "CHECK"}] \
            "$top setup path $k slack $sl ns: [get_property STARTPOINT_PIN $p] -> [get_property ENDPOINT_PIN $p]"
    }
    if {$k == 0} { note CHECK "$top no timing path found  $top.timing.rpt" }
    log_check $top $from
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
