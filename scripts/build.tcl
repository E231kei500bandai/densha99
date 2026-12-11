# build.tcl - build the Densha 99 bitstream for the Nexys A7-100T, with no clicking.
#
# Drafted with generative AI (Claude Opus, Stage 5 coder session). Starting point: the
# course Lab 6 script /home/opc/ene/work/cpe-487/fourth-lab/scripts/build.tcl (project
# mode: create_project, add_files, synth_design, opt/place/route, write_bitstream).
# What changed: non-project flow (no project folder is created), every source read as
# VHDL-2008 in dependency order, each step guarded so that a failure prints one line
# saying where it stopped and why, reports written to the output folder, and a plain summary
# with pass/fail lines at the end (docs/BUILD.md explains each line).
#
# Order (ruling R66): read, synthesise, place, route, write the bitstream; only then the
# reports and the summary, which can never stop the build or lose the bitstream. A report
# or query this Vivado does not know prints "not written" / "could not check" and keeps
# RESULT from saying PASS. Every proc of ours is run_step or starts d99_ so none can
# shadow a Vivado or Tcl command (Vivado has one named step).
#
# Run from the project folder (the one holding src/, constraints/, scripts/):
#     vivado -mode batch -source scripts/build.tcl                     the 3D picture
#     vivado -mode batch -source scripts/build.tcl -tclargs flat       the flat fallback
#     vivado -mode batch -source scripts/build.tcl -tclargs flat alt   the same, the boolean
#                                                                      spelled 1'b0 (if the
#                                                                      probe says so)
#     vivado -mode batch -source scripts/build.tcl -tclargs explore    3D, heavier timing
#                                                                      directives (slower)
# (flat and explore can be given together). Stage 5b (ruling R73): densha_top holds
# gpu_video; G_3D true is the 3D picture, false is densha_render alone (ruling R37).
# The 3D build writes to vivado_out/, the flat build to vivado_out_flat/, so neither can
# replace the other's bitstream or summary (ruling R76).
#
# A step that fails after synthesis writes what reports it can (fail_*.rpt, fail.dcp)
# before the script exits, and says which (ruling R76).
#
# NOT RUN HERE: the machine this was written on has no Vivado. Every command is from the
# documented non-project flow (UG835 / UG894) and has been stable for many releases; a
# few option or property names are written from memory and are marked "from memory"
# where they appear. Anything that cannot be checked prints "could not check" with the
# Tcl error instead of stopping the build. Assumed: Vivado 2019.1 or later.

set part xc7a100tcsg324-1
set top  densha_top
set root [file dirname [file dirname [file normalize [info script]]]]

# Sources in dependency order (packages first, the top last). Stage 5b: the 3D engine
# (src/gpu_*.vhd, in its layer-letter order) is read in both builds, because densha_top
# holds gpu_video, which is densha_render alone when G_3D is false.
set sources {
    src/densha_pkg.vhd
    src/densha_const_pkg.vhd
    src/audio_pkg.vhd
    src/gpu_a_const_pkg.vhd
    src/gpu_b_pkg.vhd
    src/gpu_c_rom_pkg.vhd
    src/gpu_d_mems.vhd
    src/vga_timing.vhd
    src/bin2bcd.vhd
    src/console_input.vhd
    src/train_physics.vhd
    src/game_fsm.vhd
    src/densha_render.vhd
    src/gpu_e_div.vhd
    src/gpu_e_div_rz.vhd
    src/gpu_e_frameseq.vhd
    src/gpu_e_mul.vhd
    src/gpu_e_trig.vhd
    src/gpu_f_clip.vhd
    src/gpu_f_fb.vhd
    src/gpu_f_pixel.vhd
    src/gpu_f_setup.vhd
    src/gpu_f_trifetch.vhd
    src/gpu_f_vertex.vhd
    src/gpu_g_raster.vhd
    src/gpu_g_scene.vhd
    src/gpu_h_draw.vhd
    src/gpu_i_engine.vhd
    src/gpu_j_core.vhd
    src/gpu_k_hud_a_const_pkg.vhd
    src/gpu_k_hud_b_pkg.vhd
    src/gpu_k_hud_c_rom_pkg.vhd
    src/gpu_k_hud_d_mems.vhd
    src/gpu_k_hud_e_flags.vhd
    src/gpu_k_hud_f_seq.vhd
    src/gpu_k_hud_g_shape.vhd
    src/gpu_k_hud_h_text.vhd
    src/gpu_k_hud_i_lines.vhd
    src/gpu_k_hud_j_state.vhd
    src/gpu_k_hud_k_stamp.vhd
    src/gpu_k_hud_l_face.vhd
    src/gpu_k_hud_m_top.vhd
    src/gpu_k_sky.vhd
    src/gpu_l_scanout.vhd
    src/gpu_m_video.vhd
    src/seven_seg_mux.vhd
    src/audio_pwm.vhd
    src/xilinx/clk_wiz_0_clk_wiz.vhd
    src/xilinx/clk_wiz_0.vhd
    src/densha_top.vhd
}
set xdc constraints/densha_top.xdc

# which picture, and whether the heavier timing directives are used (Stage 5b)
set picture 3d
set explore 0
set alt 0
if {![info exists argv]} { set argv {} }
foreach a $argv {
    switch -- $a {
        flat    { set picture flat }
        alt     { set alt 1 }
        explore { set explore 1 }
        default { puts "note: unknown argument '$a' ignored (known: flat, alt, explore)" }
    }
}
# each picture has its own output folder (ruling R76)
set outname [expr {$picture eq "flat" ? "vivado_out_flat" : "vivado_out"}]
set out [file join $root $outname]
file mkdir $out
# synth_design -generic NAME=value. How a VHDL boolean is spelled there is FROM MEMORY in
# both forms: false (the default here) and 1'b0 (-tclargs flat alt). Neither has been run;
# scripts/build_probe.tcl tries both on the owner's Vivado before any flat build, and the
# summary's Picture line reads which picture was really built.
set flat_value [expr {$alt ? "G_3D=1'b0" : "G_3D=false"}]
set synth_generic [expr {$picture eq "flat" ? [list -generic $flat_value] : {}}]

# the expectations, generated from the twin's resource table (never typed):
# build_expect.tcl (tools/s5b_expect.py) and synth_gpu_expect.tcl (tools/gen_vhdl_gpu.py)
set expect_missing {}
foreach e {build_expect.tcl synth_gpu_expect.tcl} {
    if {[catch {source [file join $root scripts $e]} err]} {
        lappend expect_missing $e
        puts "note: scripts/$e not read ([lindex [split $err \n] 0])"
    }
}

# synthesis messages are searched in the Vivado log written from here on (from memory:
# batch mode writes vivado.log in the folder Vivado was started from)
set vlog [file join [pwd] vivado.log]
if {[info exists ::env(D99_VIVADO_LOG)]} { set vlog $::env(D99_VIVADO_LOG) }
set log_from [expr {[file exists $vlog] ? [file size $vlog] : 0}]

set summary {}
set verdict PASS
set first_fail ""
set unchecked {}
set warned {}
set built 0            ;# 1 once synthesis has finished: there is a design to report on
set engine_mem_off 0   ;# the summary's engine-memory or LUT-RAM line differs from the table
set lutram_off 0

proc d99_say {line} {
    global summary
    puts $line
    lappend summary $line
}

proc d99_mark {ok what} {
    # one checked line; the first failing one becomes the verdict's reason
    global verdict first_fail
    if {$ok eq "FAIL"} {
        set verdict FAIL
        if {$first_fail eq ""} { set first_fail $what }
    }
}

# a line that needs a look but does not fail the build
proc d99_warn {what} {
    global warned
    lappend warned $what
}

proc d99_write_summary {} {
    global summary out
    if {[catch {
        set f [open [file join $out summary.txt] w]
        foreach l $summary { puts $f $l }
        close $f
    } err]} { puts "note: summary.txt not written ($err)" }
}

# A failed step. Once there is a design (after synthesis), what can still be reported is
# written first, each report on its own so one that errors loses only itself (R76):
# DRC, utilisation, timing, the route status (routing and bitstream failures) and a
# checkpoint, as fail_* in the output folder.
proc d99_stop_at {step err} {
    global out outname built
    d99_say ""
    d99_say "=========== DENSHA 99 BUILD FAILED ==========="
    d99_say "FAILED AT: $step"
    foreach l [lrange [split $err "\n"] 0 19] { d99_say "  $l" }
    if {$built} {
        set jobs [list \
            fail_drc.rpt            { report_drc -file [file join $out fail_drc.rpt] } \
            fail_utilization.rpt    { report_utilization -file [file join $out fail_utilization.rpt] } \
            fail_timing_summary.rpt { report_timing_summary -max_paths 20 -file [file join $out fail_timing_summary.rpt] }]
        if {$step eq "routing" || $step eq "bitstream"} {
            lappend jobs fail_route_status.rpt { report_route_status -file [file join $out fail_route_status.rpt] }
        }
        lappend jobs fail.dcp { write_checkpoint -force [file join $out fail.dcp] }
        set wrote {}; set lost {}
        foreach {name body} $jobs {
            if {[catch {uplevel #0 $body} e]} { lappend lost "$name ([lindex [split $e \n] 0])" } else { lappend wrote $name }
        }
        d99_say "Reports written before stopping: [expr {[llength $wrote] ? [join $wrote {, }] : {none}}] (in $outname/)"
        if {[llength $lost] > 0} { d99_say "Reports not written: [join $lost {; }]" }
    }
    d99_say "Send back: the whole $outname folder (zipped) and vivado.log from this folder."
    d99_write_summary
    exit 1
}

# a build step: any error stops the build with one line saying where
proc run_step {name body} {
    puts "=== $name ==="
    if {[catch {uplevel 1 $body} err]} { d99_stop_at $name $err }
}

# a report: an error is noted and the build carries on
proc d99_report {what body} {
    global unchecked
    if {[catch {uplevel 1 $body} err]} {
        puts "note: $what not written ([lindex [split $err \n] 0])"
        lappend unchecked "$what not written"
    }
}

# one summary line: the body computes and calls d99_say itself; any Tcl error in it
# prints "could not check" for that line instead, and RESULT cannot then say PASS
proc d99_line {label body} {
    global unchecked
    if {[catch {uplevel 1 $body} err]} {
        d99_say [format "%-15s could not check (%s)" $label [lindex [split $err \n] 0]]
        lappend unchecked $label
    }
}

if {[catch {set vv [version -short]} err]} { set vv "unknown version"; lappend unchecked "Vivado version" }
puts "=== Densha 99 build: Vivado $vv, part $part ==="

# ------------------------------------------------------------------ read
run_step "reading sources" {
    foreach f $sources {
        if {![file exists [file join $root $f]]} { error "missing file $f (run from the project folder)" }
        read_vhdl -vhdl2008 [file join $root $f]
    }
    read_xdc [file join $root $xdc]
}

# ------------------------------------------------------------------ build
# -keep_equivalent_registers: the 14 VGA output registers stay separate so each can be
# packed into its own I/O flip-flop (R66)
puts "=== picture: $picture (G_3D [expr {$picture eq {flat} ? {false} : {true}}]) ==="
run_step "synthesis" { synth_design -top $top -part $part -keep_equivalent_registers {*}$synth_generic }
set built 1
d99_report "post_synth.dcp" { write_checkpoint -force [file join $out post_synth.dcp] }
d99_report "utilization_synth.rpt" { report_utilization -file [file join $out utilization_synth.rpt] }
run_step "optimisation"   { opt_design }
# explore (on request only, ruling R73): directive names from memory (UG904)
if {$explore} {
    run_step "placement"      { place_design -directive ExtraTimingOpt }
    run_step "physical optimisation" { phys_opt_design -directive AggressiveExplore }
    run_step "routing"        { route_design -directive AggressiveExplore }
} else {
    run_step "placement"      { place_design }
    run_step "physical optimisation" { phys_opt_design }
    run_step "routing"        { route_design }
}
# route_design can return without an error while nets are left unrouted (congestion: the
# 3D build uses 120 of the part's 135 block RAMs); write_bitstream would then fail on a
# DRC error that says less. From memory: a net's ROUTE_STATUS is UNROUTED, PARTIAL or
# CONFLICTS when it is not fully routed. A wrong name here finds nothing and the build
# carries on to write_bitstream as before; an error in the query is "could not check".
if {[catch {
    set unrouted [get_nets -hierarchical -quiet -filter {ROUTE_STATUS == UNROUTED || ROUTE_STATUS == PARTIAL || ROUTE_STATUS == CONFLICTS}]
} err]} {
    puts "note: routed status could not be checked ([lindex [split $err \n] 0])"
    lappend unchecked "routed status"
} elseif {[llength $unrouted] > 0} {
    d99_stop_at "routing" "[llength $unrouted] nets are not fully routed although route_design returned (unrouted, partly routed or in conflict): most likely congestion.\nFirst: [join [lrange $unrouted 0 4] {, }]"
}
# from memory: -bin_file also writes densha_top.bin, the image for the QSPI flash (Stage 6)
run_step "bitstream" { write_bitstream -force -bin_file [file join $out densha_top.bit] }
puts "BITSTREAM_OK: $outname/densha_top.bit"

# negative setup slack: one automatic post-route phys_opt_design (ruling R73). The routed
# bitstream is kept beside it as densha_top_route.bit (R73 c); if the pass or its
# bitstream fails, densha_top.bit is put back to the routed one. Never fatal.
set bit_note "the routed design"
set wns_route ""
if {![catch {set wns_route [get_property SLACK [get_timing_paths -delay_type max -max_paths 1 -nworst 1]]}] \
        && [string is double -strict $wns_route] && $wns_route < 0} {
    puts "=== negative setup slack ($wns_route ns): one post-route phys_opt_design pass ==="
    set bit  [file join $out densha_top.bit]
    set keep [file join $out densha_top_route.bit]
    if {[catch {
        file copy -force $bit $keep
        if {[file exists [file join $out densha_top.bin]]} {
            file copy -force [file join $out densha_top.bin] [file join $out densha_top_route.bin]
        }
    } err]} {
        set bit_note "the routed design (the post-route pass was skipped: could not keep a copy: $err)"
    } elseif {[catch {
        phys_opt_design -directive AggressiveExplore
        write_bitstream -force -bin_file $bit
    } err]} {
        catch { file copy -force $keep $bit }
        catch { file copy -force [file join $out densha_top_route.bin] [file join $out densha_top.bin] }
        set bit_note "the routed design (the post-route pass failed: [lindex [split $err \n] 0])"
    } else {
        set bit_note "after the post-route phys_opt pass; the routed one (WNS $wns_route ns) is densha_top_route.bit"
    }
    puts "BITSTREAM: densha_top.bit is $bit_note"
}

# ------------------------------------------------------------------ reports (never fatal)
d99_report "post_route.dcp"         { write_checkpoint -force [file join $out post_route.dcp] }
d99_report "timing_summary.rpt"     { report_timing_summary -max_paths 20 -file [file join $out timing_summary.rpt] }
d99_report "utilization.rpt"        { report_utilization -file [file join $out utilization.rpt] }
d99_report "utilization_hier.rpt"   { report_utilization -hierarchical -file [file join $out utilization_hier.rpt] }
d99_report "drc.rpt"                { report_drc -file [file join $out drc.rpt] }
d99_report "methodology.rpt"        { report_methodology -file [file join $out methodology.rpt] }
d99_report "io.rpt"                 { report_io -file [file join $out io.rpt] }
d99_report "high_fanout.rpt"        { report_high_fanout_nets -max_nets 10 -file [file join $out high_fanout.rpt] }
d99_report "clock_utilization.rpt"  { report_clock_utilization -file [file join $out clock_utilization.rpt] }
d99_report "cdc.rpt"                { report_cdc -file [file join $out cdc.rpt] }
d99_report "datasheet.rpt"          { report_datasheet -file [file join $out datasheet.rpt] }
d99_report "check_timing.rpt"       { check_timing -file [file join $out check_timing.rpt] }

# ------------------------------------------------------------------ the summary
proc d99_count {filter} { return [llength [get_cells -hierarchical -quiet -filter $filter]] }

d99_say ""
d99_say "=========== DENSHA 99 BUILD SUMMARY (Vivado $vv) ==========="

# which hand-off zip these files came from (tools/s5_handoff.py writes VERSION.txt)
d99_line "Version" {
    set vf [file join $root VERSION.txt]
    if {[file exists $vf]} {
        set fh [open $vf r]
        set first [lindex [split [read $fh] "\n"] 0]
        close $fh
        d99_say "Version         $first"
    } else {
        d99_say "Version         no VERSION.txt (not unpacked from a hand-off zip)"
    }
}

# the pixel clock: the MMCM's CLKOUT0 must be 25.000 ns
d99_line "Pixel clock" {
    set mmcm [get_cells -hierarchical -filter {REF_NAME == MMCME2_ADV}]
    set per [get_property PERIOD [get_clocks -of_objects [get_pins -of_objects $mmcm -filter {REF_PIN_NAME == CLKOUT0}]]]
    if {![string is double -strict $per]} { error "period read as '$per'" }
    if {abs($per - 25.0) < 0.0005} {
        d99_say [format "Pixel clock     %.3f ns = 40.000 MHz                PASS" $per]
    } else {
        d99_say "Pixel clock     $per ns (want 25.000 ns)                 FAIL"; d99_mark FAIL "pixel clock"
    }
}

# timing
d99_line "Setup timing" {
    set wns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1 -nworst 1]]
    set nfail [llength [get_timing_paths -delay_type max -max_paths 1000 -slack_lesser_than 0]]
    if {![string is double -strict $wns]} { error "slack read as '$wns'" }
    if {$wns >= 0} { set r PASS } else { set r FAIL; d99_mark FAIL "setup timing" }
    d99_say [format "Setup timing    WNS %s ns, failing paths %s          %s" $wns $nfail $r]
}
d99_line "Hold timing" {
    set whs [get_property SLACK [get_timing_paths -delay_type min -max_paths 1 -nworst 1]]
    if {![string is double -strict $whs]} { error "slack read as '$whs'" }
    if {$whs >= 0} { set r PASS } else { set r FAIL; d99_mark FAIL "hold timing" }
    d99_say [format "Hold timing     WHS %s ns                         %s" $whs $r]
}

# resources (XC7A100T: 63,400 LUTs, 126,800 flip-flops, 135 RAMB36, 240 DSP48E1)
d99_line "LUTs" {
    set luts [d99_count {REF_NAME =~ LUT*}]
    set lutram [d99_count {REF_NAME =~ RAM32* || REF_NAME =~ RAM64* || REF_NAME =~ RAM128* || REF_NAME =~ RAM256*}]
    set srl [d99_count {REF_NAME =~ SRL*}]
    if {100 * $luts > 80 * $BUILD_PART_LUT} { set r WARN; d99_warn "LUTs over 80 %" } else { set r "" }
    d99_say [format "LUTs            %d of %d (%.1f %%), LUT-RAM %d, shift registers %d  %s" $luts $BUILD_PART_LUT [expr {100.0 * $luts / $BUILD_PART_LUT}] $lutram $srl $r]
}
d99_line "Flip-flops" {
    set ffs [d99_count {REF_NAME =~ FD*}]
    if {100 * $ffs > 80 * $BUILD_PART_FF} { set r WARN; d99_warn "flip-flops over 80 %" } else { set r "" }
    d99_say [format "Flip-flops      %d of %d (%.1f %%)  %s" $ffs $BUILD_PART_FF [expr {100.0 * $ffs / $BUILD_PART_FF}] $r]
}
# the picture: which build this is, read from what was built (a boolean -generic Vivado
# did not take would show here as the wrong build)
proc d99_ramb_eq {filter} {
    return [expr {[d99_count "REF_NAME =~ RAMB36* && ($filter)"] + ([d99_count "REF_NAME =~ RAMB18* && ($filter)"] + 1) / 2}]
}
d99_line "Picture" {
    set rr [d99_ramb_eq {NAME =~ u_render/*}]
    if {$picture eq "flat"} {
        # 0 block RAM is also what a filter that matched nothing gives (get_cells -quiet),
        # so the flat renderer's own DSPs must be found under the same name (R76)
        set rd [d99_count {REF_NAME == DSP48E1 && NAME =~ u_render/*}]
        if {$rr == 0 && $rd != $BUILD_DSP_FLAT} {
            error "renderer block RAM 0 but renderer DSP $rd, want $BUILD_DSP_FLAT: no evidence the name filter finds the renderer"
        }
        set ok [expr {$rr == 0}]
        set what "flat fallback (G_3D false): renderer block RAM $rr, want 0; renderer DSP $rd, want $BUILD_DSP_FLAT"
    } else {
        set ok [expr {$rr >= $BUILD_RAMB36_BUFFERS}]
        set what "3D (G_3D true): renderer block RAM $rr, want at least the $BUILD_RAMB36_BUFFERS of the frame buffers"
    }
    if {$ok} { set r PASS } else { set r FAIL; d99_mark FAIL "picture is not the $picture build" }
    d99_say [format "Picture         %s  %s" $what $r]
}
d99_line "Block RAM" {
    set all [d99_ramb_eq {NAME =~ *}]
    set rr [d99_ramb_eq {NAME =~ u_render/*}]
    set want [expr {$picture eq "flat" ? 0 : $BUILD_RAMB36_3D}]
    if {$all > $BUILD_PART_RAMB36} { set r FAIL; d99_mark FAIL "block RAM over the part" } \
    elseif {$rr == $want} { set r PASS } else { set r WARN; d99_warn "block RAM" }
    d99_say [format "Block RAM       %d of %d RAMB36 (RAMB36 %d, RAMB18 %d); renderer %d, table %d  %s" \
        $all $BUILD_PART_RAMB36 [d99_count {REF_NAME =~ RAMB36*}] [d99_count {REF_NAME =~ RAMB18*}] $rr $want $r]
}
d99_line "DSP48E1" {
    set dsp [d99_count {REF_NAME == DSP48E1}]
    set rd [d99_count {REF_NAME == DSP48E1 && NAME =~ u_render/*}]
    set want [expr {$picture eq "flat" ? $BUILD_DSP_FLAT : $GPU_DSP_EXPECT}]
    if {$rd <= $want} { set r PASS } else { set r WARN; d99_warn "DSP48E1" }
    d99_say [format "DSP48E1         %d of %d (renderer %d, table %d; physics %d, DSP or LUT both fine)  %s" \
        $dsp $BUILD_PART_DSP $rd $want [d99_count {REF_NAME == DSP48E1 && NAME =~ u_phys/*}] $r]
}
# the engine, 3D only: each memory entity's RAMB18 halves and each unit's DSPs against
# synth_gpu_expect.tcl; an entity whose instances cannot be found by name is "could not
# check", never FAIL (from memory: ORIG_REF_NAME keeps the entity name, R73)
proc d99_instances {ent} {
    return [get_cells -hierarchical -quiet -filter "IS_PRIMITIVE == 0 && (ORIG_REF_NAME == $ent || REF_NAME == $ent)"]
}
proc d99_count_in {inst filter} {
    return [d99_count "NAME =~ $inst/* && ($filter)"]
}
if {$picture eq "3d"} {
    d99_line "Engine memories" {
        set good 0; set bad {}; set lost {}
        dict for {ent halves} $GPU_MEM_EXPECT {
            set insts [d99_instances $ent]
            if {[llength $insts] == 0} { lappend lost $ent; continue }
            foreach i $insts {
                set got [expr {2 * [d99_count_in $i {REF_NAME =~ RAMB36*}] + [d99_count_in $i {REF_NAME =~ RAMB18*}]}]
                if {$got == $halves} { incr good } else { lappend bad "$i $got/$halves" }
            }
        }
        if {[llength $lost] > 0} { error "no instance found for [join $lost {, }]" }
        if {[llength $bad] == 0} { set r PASS } else { set r WARN; d99_warn "engine memories"; set engine_mem_off 1 }
        d99_say [format "Engine memories %d instances as the table (RAMB18 halves); differ: %s  %s" \
            $good [expr {[llength $bad] ? [join [lrange $bad 0 4] {; }] : "none"}] $r]
    }
    d99_line "Engine DSPs" {
        set over {}; set lost {}; set parts {}
        dict for {ent want} $GPU_DSP_UNIT {
            set insts [d99_instances $ent]
            if {[llength $insts] == 0} { lappend lost $ent; continue }
            set got 0
            foreach i $insts { incr got [d99_count_in $i {REF_NAME == DSP48E1}] }
            lappend parts "$ent $got/$want"
            if {$got > $want} { lappend over $ent }
        }
        if {[llength $lost] > 0} { error "no instance found for [join $lost {, }]" }
        if {[llength $over] == 0} { set r PASS } else { set r WARN; d99_warn "engine DSPs" }
        d99_say "Engine DSPs     [join $parts {, }]  $r"
    }
    d99_line "LUT-RAM" {
        set lr [d99_count {REF_NAME =~ RAM32* || REF_NAME =~ RAM64* || REF_NAME =~ RAM128* || REF_NAME =~ RAM256*}]
        set lo [expr {$BUILD_LUTRAM_3D * 9 / 10}]
        set hi [expr {$BUILD_LUTRAM_3D * 5 / 4}]
        if {$lr >= $lo && $lr <= $hi} { set r PASS } else { set r WARN; d99_warn "LUT-RAM"; set lutram_off 1 }
        d99_say [format "LUT-RAM         %d primitives (table %d, the vertex cache and flags; %d..%d)  %s" \
            $lr $BUILD_LUTRAM_3D $lo $hi $r]
    }
}
d99_line "Latches" {
    set latches [d99_count {REF_NAME =~ LD*}]
    if {$latches == 0} { set r PASS } else { set r FAIL; d99_mark FAIL "latches" }
    d99_say [format "Latches         %d                                  %s" $latches $r]
}

# synchronisers: 2 per console input (16 switches + 2 buttons) plus the reset's 2
d99_line "ASYNC_REG FFs" {
    set n_in [llength [get_ports -quiet {SW[*] BTNC BTNU}]]
    if {$n_in == 0} { error "no console input ports found" }
    set want_async [expr {2 * $n_in + 2}]
    set async [get_cells -hierarchical -quiet -filter {ASYNC_REG == TRUE}]
    set async_ff 0
    foreach c $async { if {[string match "FD*" [get_property REF_NAME $c]]} { incr async_ff } }
    if {[llength $async] == $want_async && $async_ff == $want_async} { set r PASS } else { set r FAIL; d99_mark FAIL "ASYNC_REG" }
    d99_say [format "ASYNC_REG FFs   %d, all plain flip-flops: %d (want 2 x %d inputs + 2 = %d)  %s" \
        [llength $async] $async_ff $n_in $want_async $r]
}

# AUD_PWM must be open drain: its pad buffer is an OBUFT (from memory: REF_NAME OBUFT)
d99_line "AUD_PWM driver" {
    set aud [get_property REF_NAME [get_cells -of_objects [get_nets -of_objects [get_ports AUD_PWM]] -filter {REF_NAME =~ OBUF*}]]
    if {$aud eq "OBUFT"} { set r PASS } else { set r FAIL; d99_mark FAIL "AUD_PWM driver" }
    d99_say "AUD_PWM driver  $aud                              $r"
}

# VGA outputs in the I/O flip-flops (ruling R63): a warning, not a failure, if fewer.
# From memory: a packed output register sits on an OLOGIC site.
d99_line "VGA in IOB" {
    set vga_ports [get_ports {VGA_R[*] VGA_G[*] VGA_B[*] VGA_HS VGA_VS}]
    if {[llength $vga_ports] == 0} { error "no VGA ports found" }
    set packed 0
    foreach p $vga_ports {
        set obuf [get_cells -of_objects [get_nets -of_objects $p] -filter {REF_NAME =~ OBUF*}]
        set inet [get_nets -of_objects [get_pins -of_objects $obuf -filter {DIRECTION == IN}]]
        set drv  [get_cells -of_objects [get_pins -leaf -of_objects $inet -filter {DIRECTION == OUT}]]
        if {[string match "FD*" [get_property REF_NAME $drv]] && [string match "OLOGIC*" [get_property SITE $drv]]} {
            incr packed
        }
    }
    set r [expr {$packed == [llength $vga_ports] ? "PASS" : "WARN"}]
    d99_say "VGA in IOB      $packed of [llength $vga_ports] outputs packed   $r"
}
# clock-to-out spread of the 14 VGA pins (from memory: DATAPATH_DELAY); the false path
# means get_timing_paths may report nothing, then see datasheet.rpt
d99_line "VGA clk-to-out" {
    set ds {}
    foreach p [get_ports {VGA_R[*] VGA_G[*] VGA_B[*] VGA_HS VGA_VS}] {
        set tp [get_timing_paths -to $p -delay_type max -max_paths 1 -quiet]
        if {$tp ne ""} { lappend ds [get_property DATAPATH_DELAY $tp] }
    }
    if {[llength $ds] == 0} { error "no timed paths to the VGA pins; see datasheet.rpt" }
    set ds [lsort -real $ds]
    d99_say [format "VGA clk-to-out  spread %.3f ns (min %.3f, max %.3f over %d pins)" \
        [expr {[lindex $ds end] - [lindex $ds 0]}] [lindex $ds 0] [lindex $ds end] [llength $ds]]
}

# every source read as VHDL-2008 (followups §4) - from memory: FILE_TYPE "VHDL 2008".
# A file Vivado's file list does not return is "could not check", not FAIL (R66).
d99_line "VHDL-2008 files" {
    set n2008 0
    foreach f $sources {
        set t [get_property FILE_TYPE [get_files [file join $root $f]]]
        if {$t eq ""} { error "no file type for $f" }
        if {$t eq "VHDL 2008"} { incr n2008 }
    }
    if {$n2008 == [llength $sources]} { set r PASS } else { set r FAIL; d99_mark FAIL "VHDL-2008 files" }
    d99_say "VHDL-2008 files $n2008 of [llength $sources]                         $r"
}

# synthesis messages in the log (as scripts/synth_gpu.tcl searches them). A latch is
# FAIL. A memory built in registers is FAIL when the line names an engine memory (a
# gpu_mem_* entity or its array mem, the vertex cache cache, its flags fla, the fetch
# queue q; from memory: the message gives the signal as <name>_reg) or when the engine
# memory or LUT-RAM line above also differs from the table; otherwise WARN with the lines
# printed: a small array meant to be registers (densha_render's six slots f_g) draws the
# same message (R76). Removed logic is listed (first five names) for a look.
d99_line "Synthesis log" {
    if {![file exists $vlog]} { error "no Vivado log at $vlog (set D99_VIVADO_LOG)" }
    set fh [open $vlog r]
    seek $fh $log_from
    set lines [split [read $fh] "\n"]
    close $fh
    set regs [concat [lsearch -all -inline $lines {*\[Synth 8-5858\]*}] [lsearch -all -inline $lines {*\[Synth 8-4767\]*}]]
    set latch [lsearch -all -inline $lines {*\[Synth 8-327\]*}]
    set eng {}
    foreach l $regs { if {[regexp {gpu_mem_|\m(mem|cache|fla|q)_reg} $l]} { lappend eng $l } }
    if {[llength $regs] + [llength $latch] == 0} { set r PASS } \
    elseif {[llength $latch] > 0 || [llength $eng] > 0 || $engine_mem_off || $lutram_off} { set r FAIL; d99_mark FAIL "synthesis log" } \
    else { set r WARN; d99_warn "synthesis log" }
    d99_say [format "Synthesis log   memory in registers %d (engine memories %d), latch messages %d  %s" \
        [llength $regs] [llength $eng] [llength $latch] $r]
    foreach l [lrange [concat $eng $latch $regs] 0 4] { d99_say "   [string range [string trim $l] 0 160]" }
    set removed [concat [lsearch -all -inline $lines {*\[Synth 8-3332\]*}] [lsearch -all -inline $lines {*\[Synth 8-6014\]*}]]
    set names {}
    foreach l [lrange $removed 0 4] {
        # from memory: the element's name is in parentheses (8-3332) or after "element" (8-6014)
        if {[regexp {\(([^)]+)\)} $l -> n] || [regexp {element (\S+)} $l -> n]} { lappend names $n } else { lappend names [string range [string trim $l] 0 80] }
    }
    d99_say [format "Removed logic   %d messages (Synth 8-3332, 8-6014; read by eye); first: %s" \
        [llength $removed] [expr {[llength $names] ? [join $names {, }] : "none"}]]
}

# the shipped generics: the top's (G_3D true, G_FLAT false) and the engine's test-only
# ones at their defaults (the list scripts/synth_gpu.tcl checks), and every generic map
# in src/ handing each of them on under its own name (G_STALL => G_STALL; R76); a text
# check of src/
d99_line "Shipped generics" {
    set bad {}; set n 0
    foreach {file name val} {
        densha_top.vhd   G_3D        {boolean := true}
        densha_top.vhd   G_FLAT      {boolean := false}
        gpu_i_engine.vhd G_LIMIT     {natural := G_MAX_SETUP_TRIS}
        gpu_i_engine.vhd G_STALL     {natural := 0}
        gpu_i_engine.vhd G_EMPTY     {boolean := false}
        gpu_i_engine.vhd G_HEAD_SLOW {natural := 0}
        gpu_j_core.vhd   G_LIMIT     {natural := G_MAX_SETUP_TRIS}
        gpu_j_core.vhd   G_STALL     {natural := 0}
        gpu_g_scene.vhd  G_LIMIT     {natural := G_MAX_SETUP_TRIS}
        gpu_g_scene.vhd  G_EMPTY     {boolean := false}
        gpu_g_scene.vhd  G_HEAD_SLOW {natural := 0}
        gpu_m_video.vhd  G_LIMIT     {natural := G_MAX_SETUP_TRIS}
        gpu_m_video.vhd  G_STALL     {natural := 0}
    } {
        set fh [open [file join $root src $file] r]
        set text [read $fh]
        close $fh
        incr n
        if {![regexp -- "\\m${name}\\s*:\\s*[string map {{ } {\s*}} $val]\\M" $text]} { lappend bad "$file $name" }
    }
    foreach f [lsort [glob -nocomplain [file join $root src gpu_*.vhd]]] {
        set fh [open $f r]
        set text [read $fh]
        close $fh
        foreach {m v} [regexp -all -inline {\mG_FLAT\s*:\s*boolean\s*:=\s*(\w+)} $text] {
            incr n
            if {$v ne "false"} { lappend bad "[file tail $f] G_FLAT" }
        }
    }
    foreach f [lsort [glob -nocomplain [file join $root src *.vhd]]] {
        set fh [open $f r]
        set text [regsub -all -line -- {--.*$} [read $fh] {}]
        close $fh
        foreach {m g a} [regexp -all -inline -nocase {\m(G_(?:FLAT|LIMIT|STALL|EMPTY|HEAD_SLOW))\s*=>\s*([^,)\s]+)} $text] {
            incr n
            if {[string tolower $g] ne [string tolower $a]} { lappend bad "[file tail $f] $g => $a" }
        }
    }
    if {[llength $bad] == 0} { set r PASS } else { set r FAIL; d99_mark FAIL "shipped generics" }
    d99_say [format "Shipped generics %d checked, not at their defaults: %s  %s" $n \
        [expr {[llength $bad] ? [join $bad {, }] : "none"}] $r]
}
if {[llength $expect_missing] > 0} {
    d99_say "Expectations    could not read [join $expect_missing {, }]: lines that need them say could not check"
    lappend unchecked "expectations"
}

# DRC and methodology (from memory: get_drc_violations, get_methodology_violations)
d99_line "DRC errors" {
    set drc_err [llength [get_drc_violations -quiet -filter {SEVERITY == Error}]]
    if {$drc_err == 0} { set r PASS } else { set r FAIL; d99_mark FAIL "DRC errors" }
    d99_say "DRC errors      $drc_err                                  $r"
}
d99_line "Methodology" {
    d99_say "Methodology     [llength [get_methodology_violations -quiet]] warnings (methodology.rpt; read by eye)"
}
d99_line "Worst paths" {
    set lines {}
    foreach tp [get_timing_paths -delay_type max -max_paths 5 -nworst 1] {
        lappend lines [format "   %s -> %s  %s" [get_property STARTPOINT_PIN $tp] [get_property ENDPOINT_PIN $tp] [get_property SLACK $tp]]
    }
    d99_say "Worst 5 setup paths (start -> end, slack ns):"
    foreach l $lines { d99_say $l }
}

d99_say "Bitstream       $outname/densha_top.bit (and densha_top.bin): $bit_note"
if {$picture eq "flat"} { d99_say "                this is the FLAT fallback picture (-tclargs flat)" }
d99_say ""
if {$verdict ne "PASS"} {
    d99_say "RESULT          FAIL (first failing line: $first_fail; the bitstream was still written)"
} elseif {[llength $unchecked] > 0} {
    d99_say "RESULT          INCOMPLETE (could not check: [join $unchecked {, }]; the bitstream was written)"
} elseif {[llength $warned] > 0} {
    d99_say "RESULT          PASS (WARN, worth a look: [join $warned {, }])"
} else {
    d99_say "RESULT          PASS"
}
d99_say "CHECK BY EYE:   docs/BUILD.md, section 5"
d99_say "If anything says FAIL or could not check: zip $outname/ with vivado.log and send it."
d99_write_summary
puts "BUILD_DONE: summary in $outname/summary.txt"
exit 0
