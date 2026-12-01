# program.tcl - load the built bitstream into the Nexys A7 over USB (JTAG).
#
# Drafted with generative AI (Claude Opus, Stage 5 coder session). Starting point: the
# course Lab 6 script /home/opc/ene/work/cpe-487/fourth-lab/scripts/program.tcl (the same
# hardware-manager commands). What changed: the bitstream path, a device found by name
# pattern instead of the fixed xc7a100t_0, and each step guarded with a plain message.
# The FPGA forgets the bitstream at power-off; run this again after each power-up
# (writing the QSPI flash so the board starts the game by itself is Stage 6).
#
# Run from the project folder, board on and plugged into the PROG/UART USB port:
#     vivado -mode batch -source scripts/program.tcl                  the 3D picture
#                                                    (vivado_out/densha_top.bit)
#     vivado -mode batch -source scripts/program.tcl -tclargs flat    the flat fallback
#                                                    (vivado_out_flat/densha_top.bit)
# It prints which bitstream it programmed (ruling R76).
# NOT RUN HERE: no Vivado or board on the build machine.

set root [file dirname [file dirname [file normalize [info script]]]]
set which "the 3D picture"
set outname vivado_out
set build_cmd "vivado -mode batch -source scripts/build.tcl"
if {![info exists argv]} { set argv {} }
foreach a $argv {
    if {$a eq "flat"} {
        set which "the FLAT fallback picture"
        set outname vivado_out_flat
        set build_cmd "vivado -mode batch -source scripts/build.tcl -tclargs flat"
    } else {
        puts "note: unknown argument '$a' ignored (known: flat)"
    }
}
set bit  [file join $root $outname densha_top.bit]

proc d99_stop_at {what hint err} {
    puts ""
    puts "PROGRAM FAILED AT: $what"
    puts "  $hint"
    puts "  Vivado said: [lindex [split $err \n] 0]"
    exit 1
}

if {![file exists $bit]} {
    d99_stop_at "finding the bitstream" "There is no $outname/densha_top.bit ($which). Run its build first: $build_cmd" "no file $bit"
}

if {[catch {open_hw_manager} err]} { d99_stop_at "opening the hardware manager" "Is this the full Vivado (not Vitis only)?" $err }
if {[catch {connect_hw_server} err]} { d99_stop_at "starting the hardware server" "Close any other Vivado window using the board and retry." $err }
if {[catch {open_hw_target} err]} {
    d99_stop_at "finding the board" "Board switched on? USB cable in the PROG/UART port? On Linux, the Digilent cable drivers must be installed (once, from the Vivado install folder)." $err
}
set dev [lindex [get_hw_devices -quiet xc7a100t*] 0]
if {$dev eq ""} {
    d99_stop_at "finding the FPGA" "A board was found but not an XC7A100T: is it the Nexys A7-100T? Found: [get_hw_devices -quiet]" "no xc7a100t device"
}
if {[catch {
    current_hw_device $dev
    refresh_hw_device -update_hw_probes false $dev
    set_property PROGRAM.FILE $bit $dev
} err]} { d99_stop_at "selecting the FPGA" "Switch the board off and on and retry." $err }
puts "=== programming $dev with $bit ==="
if {[catch {program_hw_devices $dev} err]} { d99_stop_at "programming" "Unplug and replug the USB cable, switch the board off and on, and retry." $err }
catch {refresh_hw_device $dev}
puts "PROGRAMMED: $which, $outname/densha_top.bit"
puts "PROGRAM_OK: Densha 99 is on the board (the green DONE LED is lit)."
exit 0
