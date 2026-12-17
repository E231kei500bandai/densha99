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

The seven-segment display shows speed (left four digits) and metres to go
(right four). Inside the docking window it shows the error in centimetres,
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

You need Vivado (2019.1 or later). No GUI clicking is needed. Open a terminal
in the repo folder (the one holding `src/` and `scripts/`):

1. Build the bitstream (about 25 to 45 minutes; the machine needs 16 GB of
   RAM):

   ```
   vivado -mode batch -source scripts/build.tcl
   ```

   Lines starting `===` show the step. The result and a summary go in
   `vivado_out/`. If timing fails, the script does one extra optimisation pass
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
| `CPU_RESETN` | C12 | Reset (active low), synchronised. Restarts everything |
| `SW[15:10]` | V10, U11, U12, H6, T13, R16 | Power notches P1-P6, raised from SW10 |
| `SW[9:2]` | U8, T8, R13, U18, T18, R17, R15, M13 | Brake notches B1-B8, raised from SW9 |
| `SW[1:0]` | L16, J15 | Emergency brake: at rest SW1 up, SW0 down (armed); flip both to dump the brakes |
| `BTNC` | N17 | Start a game, leave the result screen |
| `BTNU` | M18 | Horn (bonus points at the whistle signs) |

### Outputs

| Port | Pin(s) | Use |
|---|---|---|
| `VGA_R/G/B[3:0]`, `VGA_HS`, `VGA_VS` | A3 B4 C5 A4 / C6 A5 B6 A6 / B7 C7 D7 D8, B11, B12 | 800x600 at 60 Hz, 12-bit colour |
| `CA`-`CG`, `DP`, `AN[7:0]` | T10 R10 K16 K13 P15 T11 L18, H15, J17 J18 T9 J14 P14 T14 K2 U13 | 8-digit display: speed and metres to go, stop error, rank and score |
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
| `console_input` | 2-FF synchronisers, 10 ms debounce, power/brake notch count, skipped-switch detection, LED drive |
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
scripts/        build.tcl, program.tcl (batch Vivado), and the build's expected-figure tables
tools/          the Python model of the game ("twin") and the generators of the VHDL tables
tests/          pytest checks of the model; tests/vhdl/ runs the VHDL in the nvc simulator
                and compares it with the model frame by frame
docs/           BUILD.md (the full build and bench guide), architecture.md
images/         pictures for this README
```

The Python model in `tools/densha/` computes every frame with the same integer
arithmetic as the VHDL, so the simulator's pictures are the FPGA's pictures.
`python3 tools/densha_sim.py` renders them; `pytest tests/` checks the model,
and `pytest tests/vhdl/` (needs the nvc simulator) checks the VHDL against it.

## Images and Video

*(The assignment says this part is yours: photos or a video of it running on the board.)*

## Modifications

*(The assignment says this part is yours. See the citation appendix below for
where every file started.)*

## Conclusion

### Responsibilities

*(Yours: who did what.)*

### Timeline

*(Yours.)*

### Challenges

*(Yours: the difficulties and how they were solved.)*

## Appendix: starting points and generative-AI use

The course allows genAI for starter code that is then modified, for repo
formatting and for troubleshooting, and requires every use to be cited. The
table below lists every file the build reads, as its own header states it.
"Generated" files are written by the Python generators in `tools/`.

| File | Drafted / edited by | Starting point | Notes |
|---|---|---|---|
| `src/densha_pkg.vhd` | Drafted with genAI: Claude Opus, Stage 1 coder session | none |  |
| `src/densha_const_pkg.vhd` | header silent; HANDOVER §3: generator drafted with genAI (Claude Opus, Stage 1 coder session) | none | generated by `tools/densha/gen_vhdl.py` (in this repo) |
| `src/audio_pkg.vhd` | Drafted with genAI: Claude Opus, Stage 4 coder session | none | generated by `tools/densha/audio_gen.py` (in this repo) |
| `src/gpu_a_const_pkg.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none | generated by `tools/gen_vhdl_gpu.py` (in this repo) |
| `src/gpu_b_pkg.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_c_rom_pkg.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none | generated by `tools/gen_vhdl_gpu.py` (in this repo) |
| `src/gpu_d_mems.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none | generated by `tools/gen_vhdl_gpu.py` (in this repo) |
| `src/vga_timing.vhd` | Drafted with genAI: Claude Opus, Stage 1 coder session | course Lab 3 `vga_sync.vhd` |  |
| `src/bin2bcd.vhd` | Drafted with genAI: Claude Opus, Stage 2 coder session | none |  |
| `src/console_input.vhd` | Drafted with genAI: Claude Opus, Stage 2 coder session | none |  |
| `src/train_physics.vhd` | Drafted with genAI: Claude Opus, Stage 2 coder session | none |  |
| `src/game_fsm.vhd` | Drafted with genAI: Claude Opus, Stage 3 coder session | none |  |
| `src/densha_render.vhd` | Drafted with genAI: Claude Opus, Stage 1 coder session | none (a port of the project's own Python model) |  |
| `src/gpu_e_div.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_e_div_rz.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_e_frameseq.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_e_mul.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_e_trig.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_f_clip.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_f_fb.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_f_pixel.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_f_setup.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_f_trifetch.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_f_vertex.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_g_raster.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_g_scene.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_h_draw.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_i_engine.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_j_core.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_k_hud_a_const_pkg.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none | generated by `tools/gen_vhdl_hud.py` (in this repo) |
| `src/gpu_k_hud_b_pkg.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none |  |
| `src/gpu_k_hud_c_rom_pkg.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none | generated by `tools/gen_vhdl_hud.py` (in this repo) |
| `src/gpu_k_hud_d_mems.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none | generated by `tools/gen_vhdl_hud.py` (in this repo) |
| `src/gpu_k_hud_e_flags.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none |  |
| `src/gpu_k_hud_f_seq.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none |  |
| `src/gpu_k_hud_g_shape.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none |  |
| `src/gpu_k_hud_h_text.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none |  |
| `src/gpu_k_hud_i_lines.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none |  |
| `src/gpu_k_hud_j_state.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none |  |
| `src/gpu_k_hud_k_stamp.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none |  |
| `src/gpu_k_hud_l_face.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none |  |
| `src/gpu_k_hud_m_top.vhd` | Drafted with genAI: Claude Opus 5.5, Stage 5c lead session | none |  |
| `src/gpu_k_sky.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_l_scanout.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/gpu_m_video.vhd` | Drafted with genAI: Claude Opus, Stage 1b coder session | none |  |
| `src/seven_seg_mux.vhd` | Drafted with genAI: Claude Opus, Stage 4 coder session | course Lab 4 `leddec16.vhd` |  |
| `src/audio_pwm.vhd` | Drafted with genAI: Claude Opus, Stage 4 coder session | course Lab 5 `tone.vhd` |  |
| `src/xilinx/clk_wiz_0_clk_wiz.vhd` | Edited with genAI: Claude Opus, Stage 5 coder session | course Lab 3 `clk_wiz_0` files |  |
| `src/xilinx/clk_wiz_0.vhd` | Edited with genAI: Claude Opus, Stage 5 coder session | course Lab 3 `clk_wiz_0` files |  |
| `src/densha_top.vhd` | Drafted with genAI: Claude Opus, Stage 5 coder session | none for the file; takes only the clock-wizard-feeds-VGA pattern from course Lab 3 `vga_top.vhd` |  |
| `constraints/densha_top.xdc` | Drafted with genAI: Claude Opus, Stage 5 coder session | Digilent Nexys A7-100T master XDC |  |
| `scripts/build.tcl` | Drafted with genAI: Claude Opus, Stage 5 coder session | course Lab 6 `build.tcl` (changed to non-project flow) |  |
| `scripts/program.tcl` | Drafted with genAI: Claude Opus, Stage 5 coder session | course Lab 6 `program.tcl` |  |
| `scripts/build_expect.tcl` | Drafted with genAI: Claude Opus, Coder99 session | none | generated by `tools/s5b_expect.py` (in this repo) |
| `scripts/synth_gpu_expect.tcl` | Drafted with genAI: Claude Opus, Stage 1b coder session | none | generated by `tools/gen_vhdl_gpu.py` (in this repo) |

Course lab files used as starting points: Lab 3 `vga_sync.vhd`, `vga_top.vhd`
and the `clk_wiz_0` wrapper; Lab 4 `leddec16.vhd`; Lab 5 `tone.vhd`; Lab 6
`build.tcl` and `program.tcl`. Each derived file's header lists what changed.
This README was also drafted with generative AI (Ene, Claude-based), from the
project's design documents.

The Python model of the game (`tools/densha/`, the "twin" that the VHDL is
checked against bit for bit), the VHDL generators in `tools/`, and the test
suites in `tests/` (pytest for the model, nvc simulations in `tests/vhdl/`)
were drafted with genAI as well: Claude Opus and Claude Fable sessions, the
same stages as the VHDL above. Some tests read files outside this repo (the
course master XDC, git tags of the original project history) and are skipped
or fail without them.
