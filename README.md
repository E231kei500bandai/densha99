# Densha 99 — a train-driving game on the Nexys A7-100T


CPE 487 Digital System Design, Fall 2026 — final project.

![Densha 99 screens: passing CASTLE POINT, the curve, STATION AHEAD, the brake zone, a perfect stop, the controller check](images/screens.png)

*Screens from the project's bit-accurate simulator (the same picture the FPGA draws).*

## Overview

Densha 99 is a train-driving game. The board's switches are the driver's desk:
six switches are the power notches, eight are the brake notches, and the last
two are the emergency brake. A VGA monitor shows the line ahead as a textured
3D view with a HUD (signal, speed limit, distance to the stop, time, score,
speedometer). The goal is to drive between two stations, STEVENS and
WEEHAWKEN, keep to the speed limit and the timetable, and stop with the
train's marker inside the platform brackets. A stop under 1 cm is PERFECT
(the screen shows 0 cm), within 30 cm GREAT. The speed limit is 120 km/h on the
straight, 95 on the curves (CURVE 95 shows ahead) and 45 in the last 150 m; from
600 m out a yellow signal and STATION AHEAD say to slow down. On the way the
train passes a station without stopping (CASTLE POINT, then ELYSIAN): passing
its platform within 1 s of the timetable earns 1,000 points. Steady driving pays,
not speed: each stop made well and on time earns up to 3,000 points, less 100
for every second the train ran above 100 km/h.

## Expected Behavior

The seven-segment display shows speed (left four digits) and meters to go
(right four). Inside the docking window it shows the error in centimeters,
with `-` for short and `o` for over. The LEDs show what the game reads from
the switches. A skipped switch blinks, and the two RGB LEDs flash red on an
emergency stop. A PWM tone mixer on the audio jack plays the horn, the
overspeed warning, a jingle and the running noise.

Speeding trips the automatic train stop (ATS): an emergency-rate brake and a
1,000-point penalty. Overrunning the platform's end (30 m past the stop line)
also brings on the ATS brake. At the end the display shows a rank from A to E
and the score.

### Game state machine (`src/game_fsm.vhd`)

```mermaid
stateDiagram-v2
    [*] --> M_CALIB
    M_CALIB --> M_DEPART: park posture (SW = 0x03FE) and BTNC pressed
    M_DEPART --> M_RUN: 120 frames (READY / GO), train held
    M_RUN --> M_APPROACH: 150 m or less to the stop line
    M_APPROACH --> M_SCORE: stop judged (stood 60 frames with a brake on, or 600 frames regardless)
    M_SCORE --> M_DEPART: 180 frames, more legs left
    M_SCORE --> M_RESULT: last leg, or time over
    M_RESULT --> M_CALIB: BTNC
```

The train moves (`run_en = '1'`) only in `M_RUN` and `M_APPROACH`, and the
clock runs only there too. Everything in the game logic steps once per video
frame (60.317 Hz: 1056 x 628 cycles at 40 MHz), and every flip-flop is on one 40 MHz pixel clock.

### Block diagram (`src/densha_top.vhd`)

```mermaid
flowchart LR
    CLK[CLK100MHZ] --> MMCM[clk_wiz_0<br/>100 to 40 MHz]
    MMCM --> VGA[vga_timing<br/>800x600 at 60 Hz]
    SW[SW15..0, BTNC, BTNU] --> CON[console_input<br/>sync, debounce, notch count]
    VGA -- frame_tick --> CON
    CON -- notches, EB --> PHYS[train_physics<br/>speed, position]
    CON --> LEDS[LED15..0, LED16_R, LED17_R]
    PHYS -- vel, pos --> FSM[game_fsm<br/>modes, signals, ATS, score]
    CON --> FSM
    FSM -- view --> VID[gpu_video<br/>3D engine + HUD]
    VGA --> VID
    VID --> VGAOUT[VGA_R/G/B, HS, VS]
    FSM -- view --> SEG[seven_seg_mux<br/>8 digits]
    SEG --> SEGOUT[CA..CG, DP, AN7..0]
    FSM -- sound --> AUD[audio_pwm<br/>8 voices, 10-bit PWM]
    AUD --> AUDOUT[AUD_PWM, AUD_SD]
```

## Required Hardware

Nexys A7-100T, a VGA monitor and cable, the USB cable
in the PROG/UART port, and (optional) headphones or a small speaker on the
mono audio jack.

## Steps to Run

### Quick start: the ready-made bitstream

Download [`densha_top.bit`](https://github.com/E231kei500bandai/densha99/releases/latest/download/densha_top.bit)
(3.5 MB). It is the final version, already built for the Nexys A7-100T / Nexys 4 DDR, so
there is nothing to compile. Load it one of two ways:

- **With Vivado:** connect the board's PROG/UART port by USB and turn it on. Open the
  Hardware Manager, choose Open Target > Auto Connect, then Program Device, and pick
  `densha_top.bit`.
- **Without Vivado:** copy `densha_top.bit` to the top folder of a FAT32 USB stick or
  microSD card, as the only `.bit` file on it. Plug it into the board, set jumper JP1
  (MODE) to USB/SD and jumper JP2 to USB or SD to match, then turn the board on.

Then play as in step 3 below.

### Build it yourself

You need Vivado (2019.1 or later). No GUI clicking is needed. Open a terminal
in the repo folder (the one holding `src/` and `scripts/`):

1. Build the bitstream (about 25 to 45 minutes; the machine needs 16 GB of
   RAM):

   ```
   vivado -mode batch -source scripts/build.tcl
   ```

   Lines starting `===` show the step. The result and a summary go in
   `vivado_out/`. If timing fails, the script does one extra optimization pass
   by itself.
2. Turn on the board with the USB cable in PROG/UART, then program it:

   ```
   vivado -mode batch -source scripts/program.tcl
   ```

   It ends with `PROGRAM_OK` and the green DONE LED lights. The FPGA forgets
   the design at power-off, so run this again after each power-up.
3. Play: put the desk in park (SW15-SW10 down, SW9-SW1 up, SW0 down). The
   display shows `rEdy PASS`. Press BTNC, wait for READY/GO, release the brakes
   (SW9-SW2 down; leave SW1 up and SW0 down) and raise power from SW10.

A flat (2D) fallback build exists: add `-tclargs flat` to both commands.

### Or in the Vivado GUI

1. Create a new RTL project for part `xc7a100tcsg324-1` (Nexys A7-100T).
2. Add every file in `src/` and `src/xilinx/` as design sources, and set their
   file type to **VHDL 2008** (select them all in the Sources window, then
   Source File Properties).
3. Add `constraints/densha_top.xdc` as the constraint file.
4. Set `densha_top` as the top module.
5. Run Synthesis, Implementation and Generate Bitstream, then open the Hardware
   Manager and program the board.

## Inputs and Outputs

The top entity (`src/densha_top.vhd`):

```vhdl
entity densha_top is
  port (
    CLK100MHZ  : in  std_logic;
    CPU_RESETN : in  std_logic;
    SW         : in  std_logic_vector(15 downto 0);
    BTNC       : in  std_logic;
    BTNU       : in  std_logic;
    LED        : out std_logic_vector(15 downto 0);
    LED16_R    : out std_logic;
    LED17_R    : out std_logic;
    VGA_R, VGA_G, VGA_B : out std_logic_vector(3 downto 0);
    VGA_HS, VGA_VS      : out std_logic;
    CA, CB, CC, CD, CE, CF, CG, DP : out std_logic;
    AN         : out std_logic_vector(7 downto 0);
    AUD_PWM    : out std_logic;
    AUD_SD     : out std_logic
  );
end entity;
```

All pins are from the Digilent Nexys A7-100T master XDC
(`constraints/densha_top.xdc`). There are 70 pins in total.

### Inputs

| Port | Pin(s) | Use |
|---|---|---|
| `CLK100MHZ` | E3 | 100 MHz oscillator, into the MMCM only |
| `CPU_RESETN` | C12 | Reset (active low), synchronized. Restarts everything |
| `SW[15:10]` | V10, U11, U12, H6, T13, R16 | Power notches P1-P6, raised from SW10 |
| `SW[9:2]` | U8, T8, R13, U18, T18, R17, R15, M13 | Brake notches B1-B8, raised from SW9 |
| `SW[1:0]` | L16, J15 | Emergency brake: at rest SW1 up, SW0 down (armed); flip both to dump the brakes |
| `BTNC` | N17 | Start a game, leave the result screen |
| `BTNU` | M18 | Horn (bonus points at the whistle signs) |

### Outputs

| Port | Pin(s) | Use |
|---|---|---|
| `VGA_R/G/B[3:0]`, `VGA_HS`, `VGA_VS` | A3 B4 C5 A4 / C6 A5 B6 A6 / B7 C7 D7 D8, B11, B12 | 800x600 at 60 Hz, 12-bit color |
| `CA`-`CG`, `DP`, `AN[7:0]` | T10 R10 K16 K13 P15 T11 L18, H15, J17 J18 T9 J14 P14 T14 K2 U13 | 8-digit display: speed and meters to go, stop error, rank and score |
| `LED[15:0]` | H17 ... V11 | Mirror the switches. A skipped notch blinks. LED9-0 flash on an emergency dump |
| `LED16_R`, `LED17_R` | N15, N16 | Red channels of the RGB LEDs LD16/LD17: strobe red on an emergency dump (at most 50 % duty) |
| `AUD_PWM` | A11 | Audio PWM, driven low or released (never driven high) |
| `AUD_SD` | D12 | Audio amplifier enable, tied high |

**Compared with the labs it started from:** Lab 3's `vga_top` had only a
clock input and 8-bit VGA outputs. This design adds all 16 switches, BTNC, BTNU and CPU_RESETN as
inputs, and the seven-segment display, all 16 LEDs, two RGB LED channels and
the audio jack as outputs.

## Modules

| Module | Job |
|---|---|
| `clk_wiz_0` | MMCM: 100 MHz board clock to the 40 MHz pixel clock |
| `vga_timing` | 800x600 at 60 Hz sync counters, line and frame ticks |
| `console_input` | 2-FF synchronizers, 10 ms debounce, power/brake notch count, skipped-switch detection, LED drive |
| `train_physics` | Per-frame speed and position from traction, drag and braking. The train never rolls backwards |
| `bin2bcd` | Sequential binary-to-BCD for the display numbers |
| `game_fsm` | Modes, route, signals and limits, ATS, clock, scoring |
| `gpu_video` (`gpu_*.vhd`) | 3D engine (vertex, clip, raster, pixel, frame buffer), sky, HUD (`gpu_k_hud_*`), scan-out |
| `densha_render` | Flat (2D) picture, used by the fallback build |
| `seven_seg_mux` | Eight-digit scan, numbers and letters |
| `audio_pwm` | Eight tone voices, priority mixer, 10-bit PWM at 39 kHz |

### File hierarchy

```
src/            the VHDL design (densha_top.vhd is the top; gpu_*.vhd the 3D engine and HUD)
src/xilinx/     the clock wizard (100 MHz to 40 MHz)
constraints/    densha_top.xdc, pins from the Nexys A7-100T master XDC
scripts/        build.tcl and program.tcl (batch Vivado), and the build's expected-figure tables
images/         pictures for this README
```

### Verification branch

The simulation side of the project is on the
[`verification`](https://github.com/E231kei500bandai/densha99/tree/verification) branch, to keep
this one small. It has the same design plus:

- `tools/`: the Python model of the game and the generators of the VHDL tables. The model
  computes every frame with the same integer arithmetic as the VHDL.
- `tests/`: pytest checks of the model. `tests/vhdl/` runs the VHDL in the nvc simulator and
  compares it with the model.
- `docs/`: the full build and bench guide, and the architecture notes.

## Images and Video

Board photos from live Nexys A7-100T testing (VGA output on TV, 8-digit 7-segment display showing speed and distance to go, switch LEDs, and red emergency-brake strobe):

![The game on a TV over VGA: the result screen at WEEHAWKEN](images/board_tv_screen.jpg)

*The end of a test run on a TV over VGA. The train has stopped at WEEHAWKEN, 29.7 s
behind the timetable, so the stop is judged a LATE STOP. WEEHAWKEN is the last stop of
the line, so instead of moving on to the next leg the game ends here: the FINAL RANK
panel gives the grade for the whole run (rank E, 2,100 points, finished 29.7 s late),
and PRESS START asks the player to press BTNC to go back to the start screen and play
again. Around it is the HUD: the CAUTION signal
and 45 km/h limit of the brake zone (top left), 0 m to go (top center), the clock and
score (top right), the power and brake notch bars (P0, B0) with the emergency-brake plate
(bottom), and the speedometer at 0 km/h (bottom right).*

*Note: this photo is slightly outdated. It is from the first board test on 12-15, before
the final gameplay changes. In the final version the POWER bar fills from right to left,
the stop sign stands at the stop line, and the scoring is different.*

![The Nexys A7-100T as the controller: power and brake switches, LEDs, and the 7-segment display showing speed and meters to go](images/board_controls.jpg)

*The board as the driver's desk, with the emergency brake activated. The two RGB LEDs
(LD16, LD17) strobe red and the brake LEDs light up to show the emergency brake is on.
The 7-segment display shows the train slowing through 23 km/h (left four digits) with
1,299 m to go to the next stop (right four). The switches along the bottom are the
controls: SW15-SW10 are the power notches, SW9-SW2 the brake notches and SW1-SW0 the
emergency brake.*

*Note: this photo is also slightly outdated, from the same 12-15 test. In the final version
the emergency brake rests with SW1 up and SW0 down, and flipping both sets it off.*

## Modifications

- **Lab 3 (VGA):** Took Lab 3's `vga_sync` and clock and upgraded it for `800×600 @ 60 Hz` capabilities, with a consistent `40 MHz` clock to avoid sync issues. Fixed the off-by-one hsync/vsync pulse widths from the lab file and added line/frame ticks (`src/vga_timing.vhd`).
- **Lab 4 (7-Seg):** Expanded Lab 4's `leddec16` into an 8-digit display (`src/seven_seg_mux.vhd`) so it could show numbers for both speed and meters to go (and other features in the game).
- **New modules:** 16-switch debouncing and notch decoding (`src/console_input.vhd`), train simulation physics (`src/train_physics.vhd`), the station/ATS/scoring FSM (`src/game_fsm.vhd`), the 3D renderer and HUD (`src/gpu_*.vhd`), and audio synth (`src/audio_pwm.vhd`).

## Conclusion

### Responsibilities

Solo project, built with generative AI. I came up with the game concept and 16-switch controller mapping, directed the 2D-to-3D renderer switch, HUD layout, and gameplay/scoring rules, and handled the Vivado builds and Nexys A7-100T board tests. Generative AI (Claude) was used to generate and iterate on the VHDL modules, ROM/LUT tables, Python reference model, testbenches, and README draft (see Credits & AI Use below and individual source file headers).

### Timeline

- **11-17:** Submitted the project idea.
- **11-24:** Got the Python reference model working along with the first physics, input, FSM, and audio blocks.
- **11-25:** Scrapped the flat 2D view and rebuilt it as a 3D textured track renderer.
- **12-07:** Cleaned up the HUD to the open cruising-screen layout.
- **12-15:** Ran the first Vivado build and tested it live on the Nexys A7-100T (VGA TV, 7-seg, switches, and emergency-brake LEDs).
- **12-16:** Added the Stage 5d gameplay tweaks (curves, timed passes, stop sign, steady-driving bonus) and finished the poster.
- **12-17:** Built the final Stage 5d bitstream in Vivado (`40 MHz` timing met, `+0.121 ns` WNS), uploaded the release `.bit`, and ran the live board demo.

### Challenges

- **Fitting on the FPGA:** Vivado initially inferred the HUD shape/text line buffers as ~34.5k flip-flops and failed placement (`Place 30-487`), while BRAM was already at `131 / 135` RAMB36 tiles. Restructuring those buffers into distributed LUT-RAM brought the routed build down to `45,937 / 63,400` LUTs (`72.5%`, `1,837` LUT-RAM), `29,176 / 126,800` FFs (`23.0%`), and `35 / 240` DSP48E1s, closing `40 MHz` timing with `+0.121 ns` WNS (`0` latches).
- **Testing before flashing:** Checked every VHDL block pixel-for-pixel against the Python model in simulation before putting it on the board.
- **Keeping everything in sync:** Put every flip-flop on the same `40 MHz` pixel clock (`1056 × 628` cycles/frame) so there are no clock-domain issues and the game steps once per VGA frame.

## Credits & AI Use

- **Course & Board Starting Points:** Lab 3 (`vga_sync.vhd`, `vga_top.vhd`, `clk_wiz_0`), Lab 4 (`leddec16.vhd`), Lab 5 (`tone.vhd`), Lab 6 (`build.tcl`, `program.tcl`), and the Digilent Nexys A7-100T Master XDC (`constraints/densha_top.xdc`).
- **Generative AI Use:** Generative AI (Claude) was used to generate and iterate on the VHDL modules, ROM/LUT generators, Python reference model, testbenches, and README draft, as well as for Vivado/LUT-RAM troubleshooting. Individual `.vhd` and `.tcl` file headers also list their course-lab starting points (where applicable) and AI drafting provenance.
