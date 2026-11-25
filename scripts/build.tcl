# build.tcl - build the Densha 99 bitstream for the Nexys A7-100T, with no clicking.
#
# Drafted with generative AI (Claude Opus, Stage 5 coder session). Starting point: the
# course Lab 6 script /home/opc/ene/work/cpe-487/fourth-lab/scripts/build.tcl (project
# mode: create_project, add_files, synth_design, opt/place/route, write_bitstream).
# What changed: non-project flow (no project folder is created), every source read as
# VHDL-2008 in dependency order, each step guarded so that a failure prints one line
# saying where it stopped and why, reports written to vivado_out/, and a plain summary
# with pass/fail lines at the end (docs/BUILD.md explains each line).
#
# Order (ruling R66): read, synthesise, place, route, write the bitstream; only then the
# reports and the summary, which can never stop the build or lose the bitstream. A report
# or query this Vivado does not know prints "not written" / "could not check" and keeps
# RESULT from saying PASS. Every proc of ours is run_step or starts d99_ so none can
# shadow a Vivado or Tcl command (Vivado has one named step).
#
# Run from the project folder (the one holding src/, constraints/, scripts/):
#     vivado -mode batch -source scripts/build.tcl
#
# NOT RUN HERE: the machine this was written on has no Vivado. Every command is from the
# documented non-project flow (UG835 / UG894) and has been stable for many releases; a
# few option or property names are written from memory and are marked "from memory"
# where they appear. Anything that cannot be checked prints "could not check" with the
# Tcl error instead of stopping the build. Assumed: Vivado 2019.1 or later.

set part xc7a100tcsg324-1
set top  densha_top
set root [file dirname [file dirname [file normalize [info script]]]]
set out  [file join $root vivado_out]
file mkdir $out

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
    src/gpu_k_face.vhd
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

set summary {}
set verdict PASS
set first_fail ""
set unchecked {}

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

proc d99_write_summary {} {
    global summary out
    if {[catch {
        set f [open [file join $out summary.txt] w]
        foreach l $summary { puts $f $l }
        close $f
    } err]} { puts "note: summary.txt not written ($err)" }
}

proc d99_stop_at {step err} {
    d99_say ""
    d99_say "=========== DENSHA 99 BUILD FAILED ==========="
    d99_say "FAILED AT: $step"
    foreach l [lrange [split $err "\n"] 0 19] { d99_say "  $l" }
    d99_say "Send back: the whole vivado_out folder (zipped) and vivado.log from this folder."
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
run_step "synthesis" { synth_design -top $top -part $part -keep_equivalent_registers }
d99_report "post_synth.dcp" { write_checkpoint -force [file join $out post_synth.dcp] }
d99_report "utilization_synth.rpt" { report_utilization -file [file join $out utilization_synth.rpt] }
run_step "optimisation"   { opt_design }
run_step "placement"      { place_design }
run_step "physical optimisation" { phys_opt_design }
run_step "routing"        { route_design }
# from memory: -bin_file also writes densha_top.bin, the image for the QSPI flash (Stage 6)
run_step "bitstream" { write_bitstream -force -bin_file [file join $out densha_top.bit] }
puts "BITSTREAM_OK: vivado_out/densha_top.bit"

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
    d99_say [format "LUTs            %d of 63400 (%.1f %%), LUT-RAM %d, shift registers %d" $luts [expr {100.0 * $luts / 63400}] $lutram $srl]
}
d99_line "Flip-flops" {
    set ffs [d99_count {REF_NAME =~ FD*}]
    d99_say [format "Flip-flops      %d of 126800 (%.1f %%)" $ffs [expr {100.0 * $ffs / 126800}]]
}
d99_line "Block RAM" {
    d99_say [format "Block RAM       RAMB36 %d, RAMB18 %d of 135 tiles (renderer %d; its header expects 0)" \
        [d99_count {REF_NAME =~ RAMB36*}] [d99_count {REF_NAME =~ RAMB18*}] [d99_count {(REF_NAME =~ RAMB*) && NAME =~ u_render/*}]]
}
d99_line "DSP48E1" {
    d99_say [format "DSP48E1         %d of 240 (renderer %d, header expects 2; physics %d, DSP or LUT both fine)" \
        [d99_count {REF_NAME == DSP48E1}] [d99_count {REF_NAME == DSP48E1 && NAME =~ u_render/*}] [d99_count {REF_NAME == DSP48E1 && NAME =~ u_phys/*}]]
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

d99_say "Bitstream       vivado_out/densha_top.bit (and densha_top.bin)"
d99_say ""
if {$verdict ne "PASS"} {
    d99_say "RESULT          FAIL (first failing line: $first_fail; the bitstream was still written)"
} elseif {[llength $unchecked] > 0} {
    d99_say "RESULT          INCOMPLETE (could not check: [join $unchecked {, }]; the bitstream was written)"
} else {
    d99_say "RESULT          PASS"
}
d99_say "CHECK BY EYE:   docs/BUILD.md, section 5"
d99_say "If anything says FAIL or could not check: zip vivado_out/ with vivado.log and send it."
d99_write_summary
puts "BUILD_DONE: summary in vivado_out/summary.txt"
exit 0
