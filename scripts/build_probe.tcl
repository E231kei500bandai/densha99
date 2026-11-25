# build_probe.tcl - one-minute check of how this Vivado treats failing elaboration asserts.
#
# Drafted with generative AI (Claude Opus, Stage 5 coder session). Starting point: none.
# Answers docs/followups.md §4 ("CHK": does Vivado stop on a failing assert inside a
# constant function?) and §5 (game_fsm's concurrent asserts calling while-loop functions).
# Synthesises the 4-line entity scripts/probe/probe_asserts.vhd four times:
#   MODE 0 all checks pass             -> must synthesise ("ok")
#   MODE 1 failing concurrent assert   -> should stop
#   MODE 2 failing assert in a constant function (densha_render CHK form) -> should stop
#   MODE 3 failing concurrent assert over a while-loop function (game_fsm form) -> should stop
# Run from the project folder:   vivado -mode batch -source scripts/build_probe.tcl
# NOT RUN HERE (no Vivado on the build machine). From memory: synth_design takes
# -generic {NAME=value} and -mode out_of_context.

set root [file dirname [file dirname [file normalize [info script]]]]
set out  [file join $root vivado_out]
file mkdir $out
set lines {}
read_vhdl -vhdl2008 [file join $root scripts probe probe_asserts.vhd]
foreach mode {0 1 2 3} {
    # from memory: close_design drops the netlist but keeps the files read above
    catch {close_design}
    set failed [catch {synth_design -top probe_asserts -part xc7a100tcsg324-1 -mode out_of_context -generic "MODE=$mode"} err]
    if {$mode == 0} {
        set want "synthesises"
        set ok [expr {!$failed}]
    } else {
        set want "stops"
        set ok $failed
    }
    set got [expr {$failed ? "stopped" : "synthesised"}]
    lappend lines [format "PROBE MODE %d: %-11s (want: %s)  %s" $mode $got $want [expr {$ok ? "PASS" : "FAIL"}]]
    if {$failed} { lappend lines "    [lindex [split $err \n] 0]" }
}
puts ""
puts "=========== DENSHA 99 ASSERT PROBE (Vivado [version -short]) ==========="
set f [open [file join $out probe_summary.txt] w]
foreach l $lines { puts $l; puts $f $l }
close $f
puts "A FAIL on mode 1, 2 or 3 means Vivado ignores that kind of check: send vivado_out/probe_summary.txt."
exit 0
