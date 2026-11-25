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
# A mode counts as "assert stopped synthesis" only if the part of vivado.log written
# during that run holds the probe's own PROBE_... text; any other failure is "could not
# check". Modes 1-3 mean nothing unless mode 0 synthesised first (ruling R66).
# NOT RUN HERE (no Vivado on the build machine). From memory: synth_design takes
# -generic {NAME=value} and -mode out_of_context; batch mode writes vivado.log in the
# folder it was started from as it runs; close_design drops the files read, so the
# source is read again for every mode.

set root [file dirname [file dirname [file normalize [info script]]]]
set out  [file join $root vivado_out]
file mkdir $out
set src  [file join $root scripts probe probe_asserts.vhd]
set log  [file join [pwd] vivado.log]
set text {1 PROBE_CONCURRENT_ASSERT 2 PROBE_FUNCTION_ASSERT 3 PROBE_WHILE_ASSERT}

# the part of the log written since byte $from ("" if there is no log)
proc d99_log_since {log from} {
    if {![file exists $log]} { return "" }
    set f [open $log r]
    seek $f $from
    set t [read $f]
    close $f
    return $t
}

set lines {}
set zero_ok 0
foreach mode {0 1 2 3} {
    catch {close_design}
    set from [expr {[file exists $log] ? [file size $log] : 0}]
    set failed [catch {
        read_vhdl -vhdl2008 $src
        synth_design -top probe_asserts -part xc7a100tcsg324-1 -mode out_of_context -generic "MODE=$mode"
    } err]
    set first [lindex [split $err \n] 0]
    if {$mode == 0} {
        if {$failed} {
            lappend lines "PROBE MODE 0: did not synthesise (want: synthesises)  FAIL"
            lappend lines "    $first"
        } else {
            set zero_ok 1
            lappend lines "PROBE MODE 0: synthesised (want: synthesises)  PASS"
        }
        continue
    }
    set want [dict get $text $mode]
    if {!$failed} {
        lappend lines "PROBE MODE $mode: synthesised (want: stops on $want)  ASSERT IGNORED"
    } elseif {[string first $want [d99_log_since $log $from]] >= 0 || [string first $want $err] >= 0} {
        lappend lines "PROBE MODE $mode: assert stopped synthesis ($want found in vivado.log)  PASS"
    } else {
        lappend lines "PROBE MODE $mode: could not check (failed without $want in vivado.log: $first)"
    }
}
if {!$zero_ok} {
    lappend lines "mode 0 did not synthesise: modes 1 to 3 mean nothing (send probe_summary.txt and vivado.log)"
}
puts ""
if {[catch {set vv [version -short]}]} { set vv "unknown version" }
puts "=========== DENSHA 99 ASSERT PROBE (Vivado $vv) ==========="
foreach l $lines { puts $l }
if {[catch {
    set f [open [file join $out probe_summary.txt] w]
    foreach l $lines { puts $f $l }
    close $f
} err]} { puts "note: probe_summary.txt not written ($err)" }
puts "ASSERT IGNORED or could not check on mode 1, 2 or 3: send vivado_out/probe_summary.txt and vivado.log."
exit 0
