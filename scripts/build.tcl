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

# Sources in dependency order (packages first, the top last). The 3D engine files
# (src/gpu_*.vhd) are not read until Stage 5b.
set sources {
    src/densha_pkg.vhd
    src/densha_const_pkg.vhd
    src/audio_pkg.vhd
    src/vga_timing.vhd
    src/bin2bcd.vhd
    src/console_input.vhd
    src/train_physics.vhd
    src/game_fsm.vhd
    src/densha_render.vhd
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

proc say {line} {
    global summary
    puts $line
    lappend summary $line
}

proc mark {ok what} {
    # one checked line; the first failing one becomes the verdict's reason
    global verdict first_fail
    if {$ok eq "FAIL"} {
        set verdict FAIL
        if {$first_fail eq ""} { set first_fail $what }
    }
}

proc write_summary {} {
    global summary out
    set f [open [file join $out summary.txt] w]
    foreach l $summary { puts $f $l }
    close $f
}

proc stop_at {step err} {
    global out
    say ""
    say "=========== DENSHA 99 BUILD FAILED ==========="
    say "FAILED AT: $step"
    foreach l [lrange [split $err "\n"] 0 19] { say "  $l" }
    say "Send back: the whole vivado_out folder (zipped) and vivado.log from this folder."
    write_summary
    exit 1
}

proc step {name body} {
    puts "=== $name ==="
    if {[catch {uplevel 1 $body} err]} { stop_at $name $err }
}

# a query that may not exist in every Vivado version: run it, or say so
proc try_query {body} {
    if {[catch {uplevel 1 $body} res]} { return "could not check ($res)" }
    return $res
}

puts "=== Densha 99 build: Vivado [version -short], part $part ==="

# ------------------------------------------------------------------ read
step "reading sources" {
    foreach f $sources {
        if {![file exists [file join $root $f]]} { error "missing file $f (run from the project folder)" }
        read_vhdl -vhdl2008 [file join $root $f]
    }
    read_xdc [file join $root $xdc]
}

# ------------------------------------------------------------------ build
step "synthesis" { synth_design -top $top -part $part }
step "synthesis reports" {
    write_checkpoint -force [file join $out post_synth.dcp]
    report_utilization -file [file join $out utilization_synth.rpt]
}
step "optimisation"   { opt_design }
step "placement"      { place_design }
step "physical optimisation" { phys_opt_design }
step "routing"        { route_design }
step "routed reports" {
    write_checkpoint -force [file join $out post_route.dcp]
    report_timing_summary -max_paths 20 -file [file join $out timing_summary.rpt]
    report_utilization -file [file join $out utilization.rpt]
    report_utilization -hierarchical -file [file join $out utilization_hier.rpt]
    report_drc -file [file join $out drc.rpt]
    report_methodology -file [file join $out methodology.rpt]
    report_io -file [file join $out io.rpt]
    report_high_fanout_nets -max_nets 10 -file [file join $out high_fanout.rpt]
    report_clock_utilization -file [file join $out clock_utilization.rpt]
}
# reports that are useful but not needed for the summary: never stop the build on them
foreach {cmd file} {report_cdc cdc.rpt report_datasheet datasheet.rpt check_timing check_timing.rpt} {
    if {[catch {$cmd -file [file join $out $file]} err]} { puts "note: $cmd not written ($err)" }
}

# ------------------------------------------------------------------ the summary
proc count {filter} { return [llength [get_cells -hierarchical -quiet -filter $filter]] }

say ""
say "=========== DENSHA 99 BUILD SUMMARY (Vivado [version -short]) ==========="

# the pixel clock: the MMCM's CLKOUT0 must be 25.000 ns
set per [try_query {
    set mmcm [get_cells -hierarchical -filter {REF_NAME == MMCME2_ADV}]
    get_property PERIOD [get_clocks -of_objects [get_pins -of_objects $mmcm -filter {REF_PIN_NAME == CLKOUT0}]]
}]
if {[string is double -strict $per] && abs($per - 25.0) < 0.0005} {
    say [format "Pixel clock     %.3f ns = 40.000 MHz                PASS" $per]
} else {
    say "Pixel clock     $per (want 25.000 ns)                 FAIL"; mark FAIL "pixel clock"
}

# timing
set wns [try_query { get_property SLACK [get_timing_paths -delay_type max -max_paths 1 -nworst 1] }]
set whs [try_query { get_property SLACK [get_timing_paths -delay_type min -max_paths 1 -nworst 1] }]
set nfail [try_query { llength [get_timing_paths -delay_type max -max_paths 1000 -slack_lesser_than 0] }]
if {[string is double -strict $wns] && $wns >= 0} { set r PASS } else { set r FAIL; mark FAIL "setup timing" }
say [format "Setup timing    WNS %s ns, failing paths %s          %s" $wns $nfail $r]
if {[string is double -strict $whs] && $whs >= 0} { set r PASS } else { set r FAIL; mark FAIL "hold timing" }
say [format "Hold timing     WHS %s ns                         %s" $whs $r]

# resources (XC7A100T: 63,400 LUTs, 126,800 flip-flops, 135 RAMB36, 240 DSP48E1)
set luts [count {REF_NAME =~ LUT*}]
set lutram [count {REF_NAME =~ RAM32* || REF_NAME =~ RAM64* || REF_NAME =~ RAM128* || REF_NAME =~ RAM256*}]
set srl [count {REF_NAME =~ SRL*}]
set ffs [count {REF_NAME =~ FD*}]
set latches [count {REF_NAME =~ LD*}]
set b36 [count {REF_NAME =~ RAMB36*}]
set b18 [count {REF_NAME =~ RAMB18*}]
set dsp [count {REF_NAME == DSP48E1}]
set r_b [count {(REF_NAME =~ RAMB*) && NAME =~ u_render/*}]
set r_d [count {REF_NAME == DSP48E1 && NAME =~ u_render/*}]
set p_d [count {REF_NAME == DSP48E1 && NAME =~ u_phys/*}]
say [format "LUTs            %d of 63400 (%.1f %%), LUT-RAM %d, shift registers %d" $luts [expr {100.0 * $luts / 63400}] $lutram $srl]
say [format "Flip-flops      %d of 126800 (%.1f %%)" $ffs [expr {100.0 * $ffs / 126800}]]
say [format "Block RAM       RAMB36 %d, RAMB18 %d of 135 tiles (renderer %d; its header expects 0)" $b36 $b18 $r_b]
say [format "DSP48E1         %d of 240 (renderer %d, header expects 2; physics %d, DSP or LUT both fine)" $dsp $r_d $p_d]
if {$latches == 0} { set r PASS } else { set r FAIL; mark FAIL "latches" }
say [format "Latches         %d                                  %s" $latches $r]

# synchronisers: 2 per console input (16 switches + 2 buttons) plus the reset's 2
set n_in [llength [get_ports -quiet {SW[*] BTNC BTNU}]]
set want_async [expr {2 * $n_in + 2}]
set async [get_cells -hierarchical -quiet -filter {ASYNC_REG == TRUE}]
set async_ff 0
foreach c $async { if {[string match "FD*" [get_property REF_NAME $c]]} { incr async_ff } }
if {[llength $async] == $want_async && $async_ff == $want_async} { set r PASS } else { set r FAIL; mark FAIL "ASYNC_REG" }
say [format "ASYNC_REG FFs   %d, all plain flip-flops: %d (want 2 x %d inputs + 2 = %d)  %s" \
    [llength $async] $async_ff $n_in $want_async $r]

# AUD_PWM must be open drain: its pad buffer is an OBUFT (from memory: REF_NAME OBUFT)
set aud [try_query {
    get_property REF_NAME [get_cells -of_objects [get_nets -of_objects [get_ports AUD_PWM]] -filter {REF_NAME =~ OBUF*}]
}]
if {$aud eq "OBUFT"} { set r PASS } else { set r FAIL; mark FAIL "AUD_PWM driver" }
say "AUD_PWM driver  $aud                              $r"

# VGA outputs in the I/O flip-flops (ruling R63): a warning, not a failure, if fewer.
# From memory: a packed output register sits on an OLOGIC site.
set vga_ports [get_ports {VGA_R[*] VGA_G[*] VGA_B[*] VGA_HS VGA_VS}]
set packed 0
set iob_note ""
foreach p $vga_ports {
    if {[catch {
        set obuf [get_cells -of_objects [get_nets -of_objects $p] -filter {REF_NAME =~ OBUF*}]
        set inet [get_nets -of_objects [get_pins -of_objects $obuf -filter {DIRECTION == IN}]]
        set drv  [get_cells -of_objects [get_pins -leaf -of_objects $inet -filter {DIRECTION == OUT}]]
        if {[string match "FD*" [get_property REF_NAME $drv]] && [string match "OLOGIC*" [get_property SITE $drv]]} {
            incr packed
        }
    } err]} { set iob_note " (could not check $p: $err)" }
}
set r [expr {$packed == [llength $vga_ports] ? "PASS" : "WARN"}]
say "VGA in IOB      $packed of [llength $vga_ports] outputs packed$iob_note   $r"
# clock-to-out spread of the 14 VGA pins (from memory: report_datasheet lists them);
# the false path means get_timing_paths may report nothing, then see datasheet.rpt
set spread [try_query {
    set ds {}
    foreach p $vga_ports {
        set tp [get_timing_paths -to $p -delay_type max -max_paths 1 -quiet]
        if {$tp ne ""} { lappend ds [get_property DATAPATH_DELAY $tp] }
    }
    if {[llength $ds] == 0} { error "no timed paths to the VGA pins" }
    set ds [lsort -real $ds]
    format "%.3f ns (min %.3f, max %.3f over %d pins)" [expr {[lindex $ds end] - [lindex $ds 0]}] [lindex $ds 0] [lindex $ds end] [llength $ds]
}]
say "VGA clk-to-out  spread $spread"

# every source read as VHDL-2008 (followups §4) - from memory: FILE_TYPE "VHDL 2008"
set n2008 0
foreach f $sources {
    if {[catch {set t [get_property FILE_TYPE [get_files [file join $root $f]]]}]} { set t "?" }
    if {$t eq "VHDL 2008"} { incr n2008 }
}
if {$n2008 == [llength $sources]} { set r PASS } else { set r FAIL; mark FAIL "VHDL-2008 files" }
say "VHDL-2008 files $n2008 of [llength $sources]                         $r"

# DRC and methodology (from memory: get_drc_violations, get_methodology_violations)
set drc_err [try_query { llength [get_drc_violations -quiet -filter {SEVERITY == Error}] }]
set meth [try_query { llength [get_methodology_violations -quiet] }]
if {$drc_err eq "0"} { set r PASS } elseif {[string is integer -strict $drc_err]} { set r FAIL; mark FAIL "DRC errors" } else { set r "CHECK drc.rpt" }
say "DRC errors      $drc_err                                  $r"
say "Methodology     $meth warnings (methodology.rpt; read by eye)"

say "Worst 5 setup paths (start -> end, slack ns):"
if {[catch {
    foreach tp [get_timing_paths -delay_type max -max_paths 5 -nworst 1] {
        say [format "   %s -> %s  %s" [get_property STARTPOINT_PIN $tp] [get_property ENDPOINT_PIN $tp] [get_property SLACK $tp]]
    }
} err]} { say "   could not list ($err)" }

# ------------------------------------------------------------------ bitstream
# from memory: -bin_file also writes densha_top.bin, the image for the QSPI flash (Stage 6)
step "bitstream" { write_bitstream -force -bin_file [file join $out densha_top.bit] }
say "Bitstream       vivado_out/densha_top.bit (and densha_top.bin)"

say ""
if {$verdict eq "PASS"} {
    say "RESULT          PASS"
} else {
    say "RESULT          FAIL (first failing line: $first_fail; the bitstream was still written)"
}
say "CHECK BY EYE:   docs/BUILD.md, section 5"
say "If anything says FAIL or could not check: zip vivado_out/ with vivado.log and send it."
write_summary
puts "BUILD_DONE: summary in vivado_out/summary.txt"
exit 0
