# Building Densha 99 and putting it on the board

This page takes you from the zip file to the game running on your Nexys A7. You type a few commands and wait. Nothing needs clicking in Vivado.

Written by the Stage 5 coders (Claude Opus, generative AI) for Stages 5a and 5b, and updated by the Stage 5c lead session (Claude Opus 5.5) for the new HUD. The scripts have **not been run in Vivado yet**: the machine they were written on has no Vivado, so your first run is their first test. If anything goes wrong, section 7 says what to send back.

**Stage 5c (the new HUD).** The 3D picture now ends in the new HUD (`src/gpu_k_hud_*.vhd`). Its LUT-RAM figure in the table is an estimate, so a WARN on the LUT-RAM line is expected on the first run: send the line back. The example summary in section 3 ("What success looks like") shows the table's figures; the LUT, flip-flop and timing numbers in it are illustrations, not results.

**Stage 5d (the gameplay changes, December 2026).** The game logic (`src/game_fsm.vhd`) gained the curve limits, the steady-driving bonus and the timed passes. No Vivado run has timed that logic yet, and its score update is a long chain of adds inside one 25 ns clock cycle. After Run 3 (the 3D build), send back these lines from `vivado_out/summary.txt`, even when everything passes:

- the `Setup timing` and `Hold timing` lines (WNS, WHS, failing paths);
- the whole `Worst 5 setup paths` list;
- and say whether any of those paths starts or ends in `game_fsm` (names like `score_r`, `clk_r`, `pend_r`, `pass_ok_r`, `oncur_r`). If one does, also send `vivado_out/timing_summary.rpt`.

A negative WNS on a `game_fsm` path has a known fix on our side (one more pipeline step in the score update); it is not something to change in Vivado.

---

## 1. Before you start

- **Vivado** installed on your PC (any version from 2019.1 on should work; the course labs' version is fine). Open a terminal and type:

  ```
  vivado -version
  ```

  If it prints a version, note it down. That is the first thing to send back if anything fails. If it says "not recognised", see the first row of the table in section 7.
- The **Nexys A7-100T**, its **USB cable** (in the port marked PROG/UART), a **VGA monitor** and cable, and headphones or a small speaker for the audio jack (optional, but you want to hear the horn).

## 2. Get the files

The zip is named `densha99_3d_build_<date>.zip`. It sits in `dist/` in the project folder on the server and is made there by `python3 tools/s5_handoff.py`. Copy it to your PC. It serves everything on this page: the synthesis check, the probe, the 3D build and the flat fallback build. Its `VERSION.txt` says which commit it was made from.

Which zip is which (each holds its own copy of these instructions, as old as the zip):
- `densha99_3d_build_<date>.zip`: **the current design; use this one**, the newest date if there are several.
- `densha99_build_2026-11-25.zip` (also kept as `densha99_stage5a_flat_first_build.zip`): the flat first build (Stage 5a), with its own older BUILD.md inside. Use it only to repeat that first build.
- `densha99_3d_synth_check_2026-11-25.zip`: made from an earlier commit, and it holds an older `build.tcl`. It is for `scripts/synth_gpu.tcl` only. **Never run build.tcl from it.** If you have not run its check yet, use the new 3D zip for it instead.

Everything in the zip is inside one folder, `densha99`. Extract it **to `C:\`** so that you get `C:\densha99`:
- **Windows:** right-click the zip, choose **Extract All...**, change the destination box to `C:\` and press Extract. Windows suggests a folder named after the zip; if you keep that, you get `C:\densha99_3d_build_<date>\densha99` instead, which also works as long as you `cd` into the inner `densha99`. **Delete any existing `C:\densha99` first**, whatever it held, so no old file is left behind (first copy out any `vivado_out` folder you have not sent yet).
- **Linux:** delete any existing `~/densha99`, then `unzip densha99_3d_build_<date>.zip -d ~` gives `~/densha99`.

Open `C:\densha99` (or `~/densha99`). Inside you should see exactly four folders, `src`, `constraints`, `scripts` and `docs`, and the file `VERSION.txt`. This is the folder every command below is run from. Keep the path free of spaces, because Vivado dislikes them.

## 3. The runs, in order

Do them in this order, in a terminal opened **in that folder** (the one holding `src` and `scripts`): `cd C:\densha99` on Windows (PowerShell), `cd ~/densha99` on Linux. Every time below is an estimate, because this design has never been through Vivado.

| | Run | Command | About |
|---|---|---|---|
| 1 | Synthesis check of the 3D engine, if you have not done it already | `vivado -mode batch -source scripts/synth_gpu.tcl` | 10 to 25 min |
| 2 | Probe | `vivado -mode batch -source scripts/build_probe.tcl` | a few min |
| 3 | The 3D build | `vivado -mode batch -source scripts/build.tcl` | 25 to 45 min |
| 4 | The flat build, **only if asked** | `vivado -mode batch -source scripts/build.tcl -tclargs flat` | 5 to 15 min |

### Run 1: the synthesis check

It synthesises each memory of the 3D engine alone and then the engine with its picture, for this chip, and compares what they use with the design's table. It needs no board and makes no bitstream. (`-tclargs mems` runs only the memories, a few minutes.)

**Send back:** the block it prints between `==== SYNTH_GPU SUMMARY` and `==== END`. Every line says PASS or CHECK. For any CHECK line, also the file it names, under `build/synth_gpu/`. A CHECK is for us to read; it does not stop you from going on.

### Run 2: the probe

It answers two questions about your Vivado: how it treats the design's built-in self-checks, and whether it takes the switch that turns the 3D picture off. It prints four `PROBE MODE` lines, a `PROBE BOOL` line, a `PROBE BOOL ALT` line (a second spelling of the same switch) and a last line, `flat build: ...`, and saves them in `vivado_out/probe_summary.txt`.

**Send back:** `probe_summary.txt`. If `PROBE BOOL` does not say PASS, send it and **do not run the flat build** until you hear back. (If only `PROBE BOOL ALT` says PASS, the flat build's command will be the one with `-tclargs flat alt`.) The 3D build does not depend on the probe; go on with it.

### Run 3: the 3D build

```
vivado -mode batch -source scripts/build.tcl
```

It wants a PC with 16 GB of memory; Vivado may use 4 to 6 GB. Synthesis takes about 8 to 15 minutes, placing and routing 15 to 30, the bitstream 1 to 2. Vivado prints a lot while it works; the lines starting `===` show which step it is on.

**If timing fails.** If the design is too slow somewhere at 40 MHz (Setup timing below 0), the script on its own runs one extra optimisation pass after routing and writes the bitstream again. The first bitstream is kept beside it as `densha_top_route.bit`, and the summary's `Bitstream` line says which one `densha_top.bit` is. If timing still fails, a slower build with heavier settings can be asked for, only when we say so: `-tclargs explore`.

**If a step fails after synthesis**, the script writes what reports it can before it stops, and names them: `fail_drc.rpt`, `fail_utilization.rpt`, `fail_timing_summary.rpt`, `fail.dcp` and, for routing and the bitstream, `fail_route_status.rpt`. Section 7 says what to send.

If the summary says fewer than 14 VGA outputs were packed into the I/O flip-flops, that is a warning, not a fault: the picture still works, only its pixel edges may be a fraction of a nanosecond less even. Send the line back.

### Run 4: the flat build (only if asked)

The flat picture is the fallback if the 3D build fails or does not fit. `PROBE BOOL` must have said PASS (run 2).

```
vivado -mode batch -source scripts/build.tcl -tclargs flat
```

It writes everything to **`vivado_out_flat`**, so it cannot replace the 3D bitstream and summary. The summary's `Picture` line says which picture was really built; if it says FAIL, the bitstream is the other picture.

### What success looks like

The run ends with a summary like this (your numbers will differ; this is the 3D build):

```
=========== DENSHA 99 BUILD SUMMARY (Vivado 2023.2) ===========
Version         Densha 99, commit 0123456789ab (2026-11-30), zip made 2026-11-30
Pixel clock     25.000 ns = 40.000 MHz                PASS
Setup timing    WNS 1.214 ns, failing paths 0          PASS
Hold timing     WHS 0.051 ns                         PASS
LUTs            27876 of 63400 (44.0 %), LUT-RAM 2290, shift registers 12
Flip-flops      28321 of 126800 (22.3 %)
Picture         3D (G_3D true): renderer block RAM 126, want at least the 90 of the frame buffers  PASS
Block RAM       126 of 135 RAMB36 (RAMB36 120, RAMB18 12); renderer 126, table 126  PASS
DSP48E1         34 of 240 (renderer 33, table 33; physics 1, DSP or LUT both fine)  PASS
Engine memories 16 instances as the table (RAMB18 halves); differ: none  PASS
Engine DSPs     gpu_scene 4/4, gpu_vertex 6/6, gpu_clip 2/2, gpu_setup 14/14, ...  PASS
LUT-RAM         2290 primitives (table 2290, the vertex cache and flags; 2061..2862)  PASS
Latches         0                                  PASS
ASYNC_REG FFs   38, all plain flip-flops: 38 (want 2 x 18 inputs + 2 = 38)  PASS
AUD_PWM driver  OBUFT                              PASS
VGA in IOB      14 of 14 outputs packed   PASS
VGA clk-to-out  spread 0.120 ns (min 5.400, max 5.520 over 14 pins)
VHDL-2008 files 38 of 38                         PASS
Synthesis log   memory in registers 0 (engine memories 0), latch messages 0  PASS
Removed logic   212 messages (Synth 8-3332, 8-6014; read by eye); first: ...
Shipped generics 77 checked, not at their defaults: none  PASS
DRC errors      0                                  PASS
Methodology     3 warnings (methodology.rpt; read by eye)
Worst 5 setup paths (start -> end, slack ns):
   ...
Bitstream       vivado_out/densha_top.bit (and densha_top.bin): the routed design

RESULT          PASS
BUILD_DONE: summary in vivado_out/summary.txt
```

What the lines mean:
- **Pixel clock** must be exactly 40 MHz.
- **Setup timing** and **Hold timing** must show a slack (WNS, WHS) of 0 or more, which means the chip is fast enough.
- **Latches** must be 0.
- **Picture** says which picture was built (3D or flat), read from the block RAM the build really holds.
- **Block RAM**, **DSP48E1**, **Engine memories**, **Engine DSPs** and **LUT-RAM** compare what Vivado built with the design's own table. WARN means "different from the table, worth a look", not a fault; send the line back.
- **Synthesis log** FAILs on a latch, or on a memory built in registers that is one of the 3D engine's (or when the engine's memory or LUT-RAM line above is off too). Any other memory built in registers is WARN with the messages printed: the flat renderer has a six-entry table that is meant to be registers. **Removed logic** is for reading, not a fault.
- **Shipped generics** checks that no test-only setting was left on in the files, neither as a default nor where one block uses another.
- **RESULT** says PASS (WARN, ...) when everything passed but some line is worth a look.
- **ASYNC_REG** counts the flip-flops that tame the switches and buttons.
- **AUD_PWM driver** must be OBUFT: the audio pin may only pull low, never push high.
- A line saying "could not check" is not a failure of the design. It means the script asked Vivado something in words this Vivado version does not know. The bitstream is written before any of these checks, so it is there anyway; RESULT then says INCOMPLETE instead of PASS. Send it back.

Everything the 3D build writes is in the `vivado_out` folder (the flat build: `vivado_out_flat`): the bitstream `densha_top.bit`, `summary.txt`, and the reports named below.

## 4. Put it on the board

Switch the board on, then run:

```
vivado -mode batch -source scripts/program.tcl
```

That loads the 3D build. For the flat build, add `-tclargs flat`. The line `PROGRAMMED:` says which of the two went onto the board.

It takes about 30 seconds, most of it Vivado starting. It ends with `PROGRAM_OK`, and the board's green DONE LED lights. The FPGA forgets the game when it is switched off, so run this command again after each power-up. (Making the board start the game by itself from its flash memory comes in Stage 6.)

## 5. Check by eye (two minutes, after a successful build)

Open these files in `vivado_out` (the flat build: `vivado_out_flat`) with any text editor:

| Look in | Find the line | It should say |
|---|---|---|
| `timing_summary.rpt` | `Design Timing Summary`, the row under `WNS(ns)` | WNS, WHS and TNS not negative; "All user specified timing constraints are met." |
| `timing_summary.rpt` | `check_timing` section, `no_clock` and `unconstrained_internal_endpoints` | 0 for both |
| `cdc.rpt` | the summary table at the top | no `Unsafe` crossings (there is only one clock) |
| `methodology.rpt` | the list of rule IDs | copy the IDs and counts into your reply; none are expected to matter |
| `utilization_hier.rpt` | rows `u_render`, `u_phys` | 3D build: DSP 33 and block RAM 126 for `u_render`; flat build: DSP 2 and block RAM 0; `u_phys` 0 or 1 DSP |
| `vivado.log` (in the folder you ran from) | search for `ASYNC_REG` | no warning that it was ignored or that a synchroniser was put in a shift register |
| `vivado.log` | search for `process (all)` or `sensitivity` | no error (VHDL-2008 is on for every file) |
| `vivado.log` | search for `start_note` or `osc_param` | no error (procedures inside the audio process) |

## 6. How to play

The board is the train's control desk. Hold it with the switches towards you.

| Control | What it does |
|---|---|
| **SW15 to SW10** (left six) | **Power**, 6 notches. Push them up one at a time starting next to the brakes (SW10 first, SW15 last). More switches up means more power (P1 to P6). |
| **SW9 to SW2** (middle eight) | **Brake**, 8 notches. Push them up from SW9 rightwards. More switches up means more braking (B1 to B8). |
| **SW1 and SW0** (right two) | **Emergency brake**: at rest SW1 is up and SW0 down ("armed"). Flip both (SW1 down, SW0 up) to dump the brakes; one switch alone does nothing. Put them back to release. |
| **BTNC** (centre button) | **Start** a game, and leave the result screen. |
| **BTNU** (top button) | **Horn.** Sound it at the whistle signs for bonus points. |
| **CPU RESET** (red button) | Starts everything again from the beginning. |

If you skip a switch (for example SW9 and SW7 up but SW8 down), that switch's LED blinks and a warning sounds. LEDs 15..0 above the switches show what the game reads. On an emergency stop the right-hand LEDs flash and the two colour LEDs flash red.

**Starting a game:** put the desk in the **park position**: all six power switches **down**, SW9 to SW1 **up** and SW0 **down** (every brake on, emergency brake armed). The display shows `rEdy PASS`. Press **BTNC**. The screen says READY, then GO.

**Driving:** release the brakes (SW9..SW2 down; leave SW1 up and SW0 down), then raise power. The left four digits of the display show your speed in km/h; the right four show metres to the next stop. Obey the limit: 120 km/h on the straight, 95 on a curve (the HUD says CURVE 95 before one), 45 from 150 m before a stop; speeding trips the automatic brake and costs points. From 600 m out STATION AHEAD tells you to slow to 45. In the last 150 m, brake so that the train stops with the stop marker between the gold brackets on screen. A stop at 0 cm is PERFECT, within 30 cm GREAT. Steady driving pays, not speed: each stop made well and on time earns up to 3,000 points, less 100 for every second the train ran above 100 km/h on that leg (a steady 80 km/h is on time and scores best). On the way you pass a station without stopping (CASTLE POINT, then ELYSIAN): the top line reads PASS and the clock counts to its pass time; passing the platform's far end within 1 second of 0.0 earns 1,000 points (ON TIME PASS!), and then the clock rolls up to the time left to the next stop. The display shows the error in centimetres behind `-` if you are short or `o` if you are over. There are two stops, STEVENS and WEEHAWKEN; the game moves on by itself after the first. After the last, the display shows your rank and score. Press BTNC to play again.

## 7. If it fails

| You see | Likely cause | What to do / send |
|---|---|---|
| `vivado` is "not recognised" / "command not found" | Vivado is not on the PATH | Windows: use the full path, e.g. `C:\Xilinx\Vivado\2023.2\bin\vivado.bat -mode batch -source scripts/build.tcl` (change the version to yours). Linux: first `source /tools/Xilinx/Vivado/2023.2/settings64.sh` (or where yours is installed). |
| `couldn't read file "scripts/build.tcl": no such file or directory` | the terminal is not in the unzipped `densha99` folder | `cd C:\densha99` (the folder holding `src` and `scripts`) and run again |
| `FAILED AT: synthesis` | Vivado does not accept some VHDL | send `vivado_out` zipped and `vivado.log` |
| `Setup timing ... FAIL` | the design is too slow somewhere at 40 MHz, even after the automatic extra pass | the bitstream was still written and may work; send `vivado_out` zipped; we may ask for `-tclargs explore` |
| `Picture ... FAIL` | the build is not the picture asked for (with `-tclargs flat`: Vivado did not take the switch) | do not use that bitstream for the flat picture; send `summary.txt`, `probe_summary.txt` and `vivado.log` |
| `Synthesis log ... FAIL` | a memory was built from flip-flops instead of block RAM, or a latch | the bitstream may still work; send `vivado_out` zipped and `vivado.log` |
| `FAILED AT: placement` | the design does not fit, or congestion (the 3D picture uses 126 of the chip's 135 block RAMs) | send `vivado_out` zipped (the `fail_*` files are in it) and `vivado.log` |
| `FAILED AT: routing` (with a count of nets not fully routed, or without) | unrouted nets / congestion: the wires do not all fit | the same; `fail_route_status.rpt` is the one we read first. The flat build may be asked for |
| `FAILED AT: bitstream` | a pin or I/O rule (DRC), or unrouted nets / congestion | the same; `fail_drc.rpt` and `fail_route_status.rpt` are the ones we read first |
| `PROGRAM FAILED AT: finding the board` | board off, cable in the wrong port, or (Linux) cable drivers missing | check power and the PROG/UART port; on Linux install the cable drivers once from the Vivado install folder |
| `PROGRAM FAILED AT: finding the bitstream` | the build has not been run, or failed | run the build first |
| Monitor says "no signal" / "out of range" | either the design is not running, or the monitor does not take the picture | First, with SW1 down, flip SW0 up and down: **does LED0 follow SW0?** If not, the design is held in reset: the clock did not lock or CPU RESET is stuck; say so. If it does, the clock and reset are fine and the fault is the VGA cable or the monitor: check the cable, press CPU RESET once, try another monitor. A monitor that refuses the picture may want the other sync polarity, which is one constant in the design (`SYNC_ACTIVE`): report it, do not edit it. Send a photo. |

**What to send back after any run**, pass or fail:
1. The `vivado -version` line.
2. `vivado_out/summary.txt` (and `probe_summary.txt` if you ran the probe).
3. If anything says FAIL or could not check: the whole `vivado_out` folder zipped (skip the `.dcp` files if the zip is too big) and `vivado.log` from the folder you ran in.
4. The by-eye lines from section 5.
5. From the bench (section 8): a phone photo of the screen in the park position and one while driving, and your answers to the checklist.

## 8. Bench checklist (first time on the board)

- [ ] **Alive:** with SW1 down, LED0 follows SW0 up and down. (If not, the design is held in reset; stop here and report it.)
- [ ] **Picture:** the whole picture is on the monitor and centred, with no part cut off and no black band on one side. If not, use the monitor's auto-adjust button and note what it did.
- [ ] **Colours:** the sky is blue and the brake markers on screen are red (not swapped with blue).
- [ ] **Seven-segment display:** digits are sharp, with no faint ghost of a neighbouring digit, and `rEdy PASS` in the park position reads the right way round.
- [ ] **LEDs:** LEDs 15..0 follow the switches; note their colour. In a game, an emergency stop flashes the two colour LEDs (LD16, LD17) red, and they should not be painfully bright.
- [ ] **Audio, power-up and reset:** with headphones in, listen at power-up and each press of CPU RESET. Is there a thump or click, and how loud?
- [ ] **Audio, hiss:** pull the emergency brake while moving. Is the hiss a steady hiss, or does it have an audible rhythm?
- [ ] **Audio, on at all:** the horn (BTNU) sounds. If there is no sound at all, the `AUD_SD` pin's polarity is wrong; say so (it is tied high in this build).
- [ ] **Buttons:** BTNC starts a game only from the park position; BTNU sounds the horn.
- [ ] **Stage 5d, controls:** park position is SW9 to SW1 up, SW0 down (`rEdy PASS`). Raising SW10 first gives P1 with no switch blinking; raising SW15 first blinks SW10 to SW14. The on-screen POWER bar fills from the right, the BRAKE bar from the left. Flipping only SW1 or only SW0 does nothing; flipping both fires the emergency brake.
- [ ] **Stage 5d, the run:** the clock starts at 1:16.0 and the top line reads PASS CASTLE POINT. Passing the platform's far end shows ON TIME PASS! (within 1 s of 0.0) or OFF SCHEDULE, then the clock jumps up and the line reads NEXT STEVENS. On the curves the signal reads CURVE 95; from 600 m out, STATION AHEAD.
- [ ] **Stage 5d, the stop:** the red-and-white chevron sign slides past the cab in the last few metres; at a perfect stop it is out of view and the red bar sits between the gold brackets, with PERFECT STOP! and ON THE MARK. Overrunning the platform's end (30 m past the line) brings on the ATS brake; no crash.
