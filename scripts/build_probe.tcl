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
# Stage 5b (ruling R73): then scripts/probe/probe_bool.vhd twice, without and with
# -generic G_B=false, to see whether this Vivado applies a boolean generic given that way
# (the flat build is -tclargs flat, which passes -generic G_3D=false). The register that
# survives synthesis names the value seen: probe_true_q or probe_false_q.
# A third run spells it -generic G_B=1'b0 (PROBE BOOL ALT, for -tclargs flat alt; R76).
# Both spellings are from memory. The last line says which flat command to use, if any.
#   BOOL: false taken -> PASS; still true -> BOOL GENERIC IGNORED (do not trust a flat
#   build; the summary's Picture line would also say FAIL); neither -> could not check.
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

# the boolean generic (Stage 5b): which register survives, with no -generic and with
# -generic G_B=false (from memory: a register signal x becomes cell x_reg)
set bsrc [file join $root scripts probe probe_bool.vhd]
set seen {}
foreach {case gen} {default {} false {-generic G_B=false} alt {-generic G_B=1'b0}} {
    catch {close_design}
    if {[catch {
        read_vhdl -vhdl2008 $bsrc
        synth_design -top probe_bool -part xc7a100tcsg324-1 -mode out_of_context {*}$gen
        set t [llength [get_cells -hierarchical -quiet *probe_true_q*]]
        set f [llength [get_cells -hierarchical -quiet *probe_false_q*]]
    } err]} {
        lappend seen $case "error: [lindex [split $err \n] 0]"
        continue
    }
    if {$t > 0 && $f == 0} { lappend seen $case true } elseif {$f > 0 && $t == 0} { lappend seen $case false } \
    else { lappend seen $case "unclear (true cells $t, false cells $f)" }
}
set sd [dict get $seen default]
set sf [dict get $seen false]
set sa [dict get $seen alt]
if {$sd eq "true" && $sf eq "false"} {
    lappend lines "PROBE BOOL: -generic G_B=false taken (default true, given false)  PASS"
} elseif {$sd eq "true" && $sf eq "true"} {
    lappend lines "PROBE BOOL: -generic G_B=false IGNORED (still true): a flat build would be 3D  BOOL GENERIC IGNORED"
} else {
    lappend lines "PROBE BOOL: could not check (default: $sd; given false: $sf)"
}
# the second spelling (R76; both are from memory), for -tclargs flat alt
if {$sd eq "true" && $sa eq "false"} {
    lappend lines "PROBE BOOL ALT: -generic G_B=1'b0 taken (default true, given 1'b0)  PASS"
} elseif {$sd eq "true" && $sa eq "true"} {
    lappend lines "PROBE BOOL ALT: -generic G_B=1'b0 IGNORED (still true)  BOOL GENERIC IGNORED"
} else {
    lappend lines "PROBE BOOL ALT: could not check (default: $sd; given 1'b0: $sa)"
}
if {$sd eq "true" && $sf eq "false"} {
    lappend lines "flat build: use -tclargs flat"
} elseif {$sd eq "true" && $sa eq "false"} {
    lappend lines "flat build: use -tclargs flat alt (this Vivado takes only the second spelling)"
} else {
    lappend lines "flat build: do not run the flat build; send probe_summary.txt and vivado.log"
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
puts "ASSERT IGNORED, BOOL GENERIC IGNORED or could not check: send vivado_out/probe_summary.txt and vivado.log."
exit 0
