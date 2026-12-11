# Densha 99 — System Architecture & Module Contracts

**Held by:** the Orchestrator (Fable 5.2). **Status:** v1.1 (2026-11-24: amendments A1/A2 from the Stage 0 design gate, rulings R17..R20).
**Changing it:** a coder proposes an amendment in its stage design; the orchestrator edits this file. A contract is never changed by writing code that disagrees with it.

Where this file and `docs/direction.md` disagree about *look or feel*, direction wins. Where they disagree about *widths, clocks or units*, this file wins. Conflicts found between the older docs are settled in `docs/open-decisions.md` §5.

---

## 1. Ground rules for every source file

1. **One clock.** Every flip-flop in the design is clocked by `clk_pix` (40 MHz). The 100 MHz oscillator feeds the MMCM and nothing else. No derived or gated clocks; slow things use clock-enable pulses.
2. **One reset.** `rst` is synchronous, active-high, generated in `densha_top`: `CPU_RESETN and locked` goes through two flip-flops clocked by `clk_pix` (initial value '0', `ASYNC_REG` set) and `rst` is the inverse of the second, so reset is held from configuration until two clean clock edges after the MMCM locks and the button is released (ruling R63; this replaces the earlier combinational "OR `not locked`").
3. **`ieee.numeric_std` only.** Never `std_logic_unsigned` / `std_logic_arith`. Arithmetic ports are `unsigned` / `signed` with the exact widths below; `std_logic_vector` is for bit-bags (switches, LEDs, segments) and board pins.
4. **No `/`, `mod`, `rem`** on signals or variables anywhere in `src/`. Constant-by-constant arithmetic in a package is fine. Multiplication by a signal is free in the frame-setup and line-setup phases. In the per-pixel path it is allowed only in the forms listed in §7a (ruling R34): a registered multiply no larger than 7×4 bits built from LUTs, or one inferred DSP multiply with a register on its inputs and on its output, never two in series without a register between them. A **bit-serial** divide (shift, compare, subtract, one quotient bit per clock) is allowed in frame setup only (ruling R17); it is a subtractor and a shift register, not the `/` operator.
5. **No latches, no inferred memories without a reset story.** Every `case` has `when others`; every combinational process assigns every output on every path.
6. **No silent wrap.** Every subtraction on `unsigned` is guarded or saturating; every counter states its maximum next to its declaration.
7. **Asynchronous inputs** (`SW`, `BTN*`, `CPU_RESETN`) pass through a 2-FF synchroniser before any logic.

---

## 2. Clock, video timing and the frame

| Constant | Value | Note |
|---|---|---|
| `CLK_PIX_HZ` | 40 000 000 | MMCM: 100 MHz × 10 ÷ 25. The course `clk_wiz_0` wrapper from Lab 3 is the starting point (it ships at ×10.125 ÷ 25.25 = 40.099 MHz); the two generics are changed to give exactly 40 MHz. |
| Video mode | 800×600 @ 60 Hz | Same mode as Labs 3 and 6, proven on his monitor. The 50 MHz / 72 Hz option is dropped. |
| H total / V total | 1056 / 628 | H: 800 active, 40 FP, 128 sync, 88 BP. V: 600 active, 1 FP, 4 sync, 23 BP. |
| `FRAME_CYCLES` | 663 168 | 1056 × 628. Frame rate is 60.317 Hz, **not** 60. Every time constant derives from this number. |
| Sync polarity | active-low | As in the course `vga_sync` (lab-proven). A package constant `SYNC_ACTIVE`. |

**The frame is the game's unit of time.** All game state (inputs snapshot, physics, rules, picture parameters) updates once per frame, during vertical blanking, in a fixed order, and is frozen for the whole of active video. Nothing the player sees can change mid-frame.

```
frame_tick (row 600, col 0)
   └─> console_input  snapshots the debounced console        (1 cycle)
        └─> train_physics  one integration step              (≤ 256 cycles)
             └─> game_fsm  one rules step, builds the view   (≤ 4 096 cycles)
                  └─> densha_render  frame setup             (≤ 16 896 cycles = 16 lines)
```

Each stage starts on the previous stage's one-cycle `done` pulse. The whole chain must finish before row 627's `line_tick` (28 512 cycles after `frame_tick`); the budgets above sum to 21 249. Each budget is a testbench assertion in the stage that builds the module.

Controls that flow backwards (`run_en`, `pos_clr`, `ats_brake`, `strobe_en` from the FSM) take effect on the next frame. That one-frame latency is part of the contract and the twin reproduces it.

Things that are **not** frame-based and run in raw clock cycles: debouncing, the 7-segment digit scan, and audio. They are specified in real time and tested on their own.

---

## 3. Units and fixed-point formats

No floating point exists anywhere, including the twin's hardware path.

| Quantity | Signal | Type | Unit |
|---|---|---|---|
| Position along the route | `pos_q` (internal) | `unsigned(39 downto 0)` | mm, Q24.16 |
| | `pos_mm` | `unsigned(23 downto 0)` | mm (= `pos_q(39 downto 16)`), max 16.7 km |
| Speed | `vel` | `unsigned(25 downto 0)` | **UV** = 2⁻¹⁶ mm per frame |
| Acceleration | table constants | `unsigned(15 downto 0)` | UV per frame |
| Distance to stop line | `dist_mm` | `signed(24 downto 0)` | mm; positive = short of the line, negative = past it |
| Game clock | `time_bcd` | `unsigned(15 downto 0)` | BCD `M SS T` (tenths) |

The integration step is exactly `vel <= vel + traction − (drag + brake)`, saturating at 0, then `pos_q <= pos_q + vel` with the new `vel`, saturating at 2^40 − 1. No scaling inside the step. There is no upper clamp: the highest reachable speed is bounded by the P6 cut-out (`VEL_MAX` = `CUT(6) + DRAG_UV − 1 + POWER_UV(6) − DRAG_UV` = 30,194,509 UV, just over 100 km/h), asserted below 2^26 at elaboration and checked every frame in the testbench. Drag is subtracted every frame, at rest too, where the clamp at 0 absorbs it. Traction is applied only with the brake at B0, no emergency or ATS brake, and `vel < CUT(p) + DRAG_UV`, so that under power the speed never falls below the cut-out and the readout holds steady at it (ruling R49); `power_cut` is raised when a power notch is set together with any brake, emergency or ATS brake (ruling R47).

Conversion constants (computed offline, from `FRAME_CYCLES / CLK_PIX_HZ`):

- 1 km/h = **301 815 UV**. 100 km/h = 30 181 513 UV (25 bits).
- 1 km/h/s = **5 004 UV per frame** (table values are rounded individually, see below).
- Speed limits are compared in UV against pre-multiplied constants (`45 × 301815`, `95 × 301815`). Speed is never converted to km/h to make a decision.
- For display only: `speed_kmh = (vel × 14231) >> 32` (2³² ÷ 301 815 = 14 230.46, rounded **up**, ruling R22). With this constant a train sitting exactly on a decision threshold `k × 301815` displays `k` for every `k` in 0..127, so the number the player reads agrees with the limit the game enforces; the price is that the display turns over at most 0.005 km/h early. The product is 40 bits.
- Metres and centimetres for display come from reciprocal multiplies of `dist_mm` (÷1000, ÷10). The twin must prove each reciprocal exact over its whole input range by exhaustive test, and the same constant goes into VHDL.
- The game clock is a phase accumulator: each frame `acc += 663168`; while `acc ≥ 4 000 000`, subtract it and tick one tenth. Exact, no divider. The clock digits are counted in BCD directly.
- "8 Hz" blink is `frame_ctr(2)`: 7.54 Hz. "2 Hz" is `frame_ctr(4)`: 1.88 Hz.

**Notch table** (UV per frame; the table lives in one place, see §9):

| Brake | km/h/s | UV/frame | | Power | km/h/s | UV/frame | Cuts out above |
|---|---|---|---|---|---|---|---|
| drag (always) | 0.05 | 250 | | P1 | 0.6 | 3 002 | 15 km/h |
| B1 | 0.4 | 2 002 | | P2 | 1.0 | 5 004 | 30 km/h |
| B2 | 0.8 | 4 003 | | P3 | 1.4 | 7 005 | 50 km/h |
| B3 | 1.4 | 7 005 | | P4 | 1.8 | 9 007 | 70 km/h |
| B4 | 2.0 | 10 008 | | P5 | 2.2 | 11 008 | 88 km/h |
| B5 | 2.6 | 13 010 | | P6 | 2.6 | 13 010 | 100 km/h |
| B6 | 3.2 | 16 012 | | | | | |
| B7 | 3.8 | 19 015 | | | | | |
| B8 | 4.4 | 22 017 | | | | | |
| EB / ATS | 5.5 | 27 521 | | | | | |

Brake rates are from `docs/rules/arcade-physics.md`. Power rates were not specified anywhere; these are the orchestrator's (open-decisions §5). A power notch applies its rate while `vel` is below its cut-out plus one frame of drag and nothing above that, so the train settles at the cut-out speed and never dips under it. Sanity check that the numbers make a game: 45 km/h to a stand at B4 takes 137 m with drag (141 m without), inside the 150 m brake zone.

---

## 4. Module map

| Entity | Built in | Domain | Job |
|---|---|---|---|
| `densha_pkg` (package) | Stage 1, grows | — | Hand-written types: `view_t`, `snd_t`, enums. |
| `densha_const_pkg` (package) | Stage 1, generated | — | Every shared number and ROM, emitted from the twin's `consts.py`. Never edited by hand. |
| `vga_timing` | Stage 1 | cycle | Counters, sync, `line_tick`, `frame_tick`, `frame_ctr`. |
| `densha_render` | Stage 1 | frame + pixel | View in, 12-bit colour out. Owns sync delay-matching. |
| `console_input` | Stage 2 | cycle → frame | Synchronise, debounce, popcount, gap detect, EB decode, LED bars. |
| `train_physics` | Stage 2 | frame | `vel`, `pos`. |
| `bin2bcd` | Stage 2 | frame | Sequential double-dabble, shared utility. |
| `game_fsm` | Stage 3 | frame | Modes, route, signals, ATS, clock, scoring. Builds `view_t` and `snd_t`. |
| `seven_seg_mux` | Stage 4 | cycle | The VMU. Formats and scans 8 digits from the view. |
| `audio_pwm` | Stage 4 | cycle | Tone generators and priority mixer, one bit out. |
| `densha_top` | Stage 5 | — | MMCM, reset, wiring, the `AUD_PWM` tri-state. No logic of its own. |

`console_input` and `bin2bcd` are additions to the roadmap's original six: the AGENTS.md invariants (debounce, popcount, gap annunciator) need a home, and it should not be the physics engine.

---

## 5. Shared types (`densha_pkg`)

```vhdl
type mode_t   is (M_CALIB, M_DEPART, M_RUN, M_APPROACH, M_SCORE, M_RESULT);
type aspect_t is (A_GREEN, A_YELLOW, A_RED);
type banner_t is (BN_NONE, BN_CONTROLLER_READY, BN_READY_GO, BN_BRAKE_ZONE,
                  BN_PERFECT, BN_GREAT, BN_LATE, BN_SHORT, BN_OVERRUN,
                  BN_BUFFER_COLLISION, BN_EMERGENCY, BN_ATS, BN_TIME_OVER);
type jingle_t is (J_NONE, J_DEPART, J_VICTORY, J_FAIL);

type view_t is record                      -- everything a frame is drawn from
  mode       : mode_t;
  frame_ctr  : unsigned(7 downto 0);       -- blink phases, animation
  pos_mm     : unsigned(23 downto 0);      -- camera position on the route
  leg        : std_logic;                  -- '0' = running to stop 1, '1' = to stop 2
  speed_bcd  : unsigned(11 downto 0);      -- km/h, 3 digits
  dist_bcd   : unsigned(15 downto 0);      -- m to stop line, 4 digits, 0 once past
  err_bcd    : unsigned(11 downto 0);      -- cm from stop line, 3 digits, saturates 999
  err_over   : std_logic;                  -- '1' = past the line
  dock       : std_logic;                  -- within 2 m of the line
  sw         : std_logic_vector(15 downto 0);  -- debounced console, for the receptors
  gap_mask   : std_logic_vector(15 downto 0);  -- '1' on each skipped switch
  p_notch    : unsigned(2 downto 0);       -- 0..6
  b_notch    : unsigned(3 downto 0);       -- 0..8
  eb_armed   : std_logic;
  eb_dump    : std_logic;
  power_cut  : std_logic;
  overspeed  : std_logic;
  ats        : std_logic;
  aspect     : aspect_t;
  limit_bcd  : unsigned(7 downto 0);       -- current line limit, km/h, 2 digits
  time_bcd   : unsigned(15 downto 0);      -- M SS T
  time_late  : std_logic;                  -- clock has passed zero and is counting up
  score_bcd  : unsigned(23 downto 0);      -- 6 digits
  banner     : banner_t;
  wipe       : unsigned(9 downto 0);       -- shutter opening, 0..600: rows 300-(wipe>>1) .. 299+(wipe>>1) show the game
  rank       : unsigned(2 downto 0);       -- 0 = A .. 4 = E, result screen
  fx_flash   : std_logic;                  -- red flash (collision)
  fx_shake   : std_logic;                  -- screen shake (collision)
end record;

type snd_t is record                       -- levels are held; events last one frame
  horn       : std_logic;                  -- level
  emg_hiss   : std_logic;                  -- level
  overspeed  : std_logic;                  -- level
  power_cut  : std_logic;                  -- level
  gap_blip   : std_logic;                  -- event (audio_pwm edge-detects)
  ok_chirp   : std_logic;                  -- event
  jingle     : jingle_t;
  jingle_go  : std_logic;                  -- event
end record;
```

The enum orders above are the encoding. The twin mirrors them with the same names in the same order.

**The scenery is a pure function of `pos_mm` and the route constants.** Platforms, whistle signs, catenary poles and the stop line are placed by the route table in `densha_const_pkg`; the FSM does not pass object lists. A frame is therefore a pure function of one `view_t`. That sentence is the whole verification strategy: the same view goes into the twin and into the VHDL testbench, and the two frames must be identical.

---

## 6. Entity contracts

Every entity also has `clk : in std_logic; rst : in std_logic;`.

### `vga_timing`
| Port | Dir | Type | Meaning |
|---|---|---|---|
| `col` | out | `unsigned(10 downto 0)` | 0..1055; 0..799 visible |
| `row` | out | `unsigned(9 downto 0)` | 0..627; 0..599 visible |
| `active` | out | `std_logic` | `col < 800 and row < 600` |
| `hsync`, `vsync` | out | `std_logic` | Raw, aligned with `col`/`row` |
| `line_tick` | out | `std_logic` | One cycle at `col = 800`, every line |
| `frame_tick` | out | `std_logic` | One cycle at `row = 600, col = 0` |
| `frame_ctr` | out | `unsigned(7 downto 0)` | Increments on `frame_tick`, free-running |

Reset puts the counters at `row = 600, col = 0`, so the first cycle after reset is a `frame_tick` and the first frame shown is a whole one. Sync pulses are exactly 128 cycles and 4 lines (§2); the Lab 3 file this descends from has both one too long, and the header of `vga_timing.vhd` says so (ruling R33).

### `densha_render`
| Port | Dir | Type | Meaning |
|---|---|---|---|
| `col`, `row`, `active`, `hsync_in`, `vsync_in`, `line_tick` | in | as above | From `vga_timing` |
| `setup` | in | `std_logic` | Pulse: latch `vw`, run frame setup |
| `vw` | in | `view_t` | The view. The port is named `vw` on every entity because `view` is a reserved word in VHDL-2019 (ruling R39); the type keeps the name `view_t` |
| `rgb` | out | `unsigned(11 downto 0)` | `R(11:8) G(7:4) B(3:0)`; zero outside `active` |
| `hsync`, `vsync` | out | `std_logic` | Delayed by `RENDER_LATENCY`, aligned with `rgb` |

A `setup` pulse starts frame setup only inside the start window: vertical blanking with at least `FRAME_SETUP_BUDGET` cycles left before the `line_tick` of row `V_TOTAL − 1`, i.e. at frame position `row·H_TOTAL + col ≤ (V_TOTAL − 1)·H_TOTAL + H_ACTIVE − FRAME_SETUP_BUDGET` (row 611, column 800 at 800x600). A pulse outside the window is latched and starts frame setup at row `V_ACTIVE` of the next vertical blanking, so the frame after it is still drawn from the previous view (ruling R45). A `setup` pulse while frame setup is busy restarts it from the newer `view`. With no `setup` since reset, frame setup runs once on the all-zero view (`M_CALIB`). "Frame setup cycles" means the cycles from the accepted `setup` to the last frame-register write. Line registers are kept in two banks: line setup writes the next row's bank, and one commit at `col = 1055` makes it current (ruling R33).

Three phases, and work may only happen in the phase that can afford it:

1. **Frame setup** (once, after `setup`): anything that needs a divide or a multiply per object. Sequential, multi-cycle.
2. **Line setup** (after each `line_tick`, prepares the *next* row): everything that depends on the row but not the column. Edges, depth, tie phase, which text line, the 50-cell text line buffer. Results are registered. Budget: **240 cycles** of the 256 in horizontal blanking, counted by the twin and asserted.
3. **Pixel path** (every cycle): comparisons of `col` against registered values, small ROM lookups, a priority mux. Adds, compares, shifts and LUTs only. Adds, compares, shifts and LUTs, plus the block-RAM reads, accumulators and registered multiplies listed in §7a. `RENDER_LATENCY` is a generated constant, at most 8 (the flat Stage 0 picture uses 3); the testbench checks the alignment against the sync edge, not against the constant.

### `console_input`
| Port | Dir | Type | Meaning |
|---|---|---|---|
| `sw_raw` | in | `std_logic_vector(15 downto 0)` | Board pins |
| `btnc_raw`, `btnu_raw` | in | `std_logic` | Board pins |
| `frame_tick` | in | `std_logic` | Snapshot moment |
| `strobe_en` | in | `std_logic` | '1' in driving modes: enables gap and EB strobes |
| `blink` | in | `std_logic` | `frame_ctr(2)` |
| `sw` | out | `std_logic_vector(15 downto 0)` | Debounced, frame-snapshotted |
| `btnc`, `btnu` | out | `std_logic` | Debounced levels, frame-snapshotted |
| `p_notch` | out | `unsigned(2 downto 0)` | popcount of `sw(15 downto 10)` |
| `b_notch` | out | `unsigned(3 downto 0)` | popcount of `sw(9 downto 2)` |
| `eb_armed` | out | `std_logic` | `sw(1) xor sw(0)` |
| `eb_dump` | out | `std_logic` | `sw(1) and sw(0)` |
| `gap_mask` | out | `std_logic_vector(15 downto 0)` | Bit *i* set when switch *i* is down and a switch further from its bank's base (`SW15`, `SW9`) is up. Bits 1..0 always '0'. |
| `led` | out | `std_logic_vector(15 downto 0)` | See below |
| `led_rgb_r` | out | `std_logic_vector(1 downto 0)` | Red channels of LD17, LD16; duty ≤ 50 % |
| `done` | out | `std_logic` | Pulse one cycle after `frame_tick` |

- Debounce: an output bit changes only after its input has been stable for 10 ms (400 000 cycles); anything shorter never appears. Applies to all 16 switches and both buttons.
- All `out` ports except `led`/`led_rgb_r` change only at `frame_tick`, so physics and rules see the same console within a frame.
- The FSM does its own edge detection on `btnc`; there are no single-cycle press pulses to miss.
- LEDs: `led(i) = sw(i)` for the bars; a skipped switch's LED blinks with `blink` instead of staying dark; on `eb_dump`, `led(9 downto 0)` all follow `blink`. Strobes only while `strobe_en = '1'`.

### `train_physics`
| Port | Dir | Type | Meaning |
|---|---|---|---|
| `step` | in | `std_logic` | Pulse: one frame |
| `run_en` | in | `std_logic` | '0' holds the train: `vel` forced to 0, `pos` frozen |
| `pos_clr` | in | `std_logic` | Zero `pos` and `vel` (new game) |
| `p_notch`, `b_notch`, `eb_dump` | in | as above | |
| `ats_brake` | in | `std_logic` | Forces the EB rate |
| `vel` | out | `unsigned(25 downto 0)` | UV |
| `pos_mm` | out | `unsigned(23 downto 0)` | mm |
| `speed_bcd` | out | `unsigned(11 downto 0)` | km/h, floor, for display |
| `power_cut` | out | `std_logic` | Brake and throttle both applied; traction is zero |
| `done` | out | `std_logic` | Pulse |

Per step: net = traction (0 if `b_notch > 0`, `eb_dump`, `ats_brake`, or above the notch's cut-out) − drag − brake. `vel` saturates at 0 and never goes negative; the train never rolls backwards.

### `game_fsm`
| Port | Dir | Type | Meaning |
|---|---|---|---|
| `step` | in | `std_logic` | Pulse (physics `done`) |
| console outputs, `vel`, `pos_mm`, `speed_bcd`, `power_cut`, `frame_ctr` | in | as above | |
| `run_en`, `pos_clr`, `ats_brake`, `strobe_en` | out | `std_logic` | Take effect next frame |
| `vw` | out | `view_t` | Registered; valid from `done` until the next `done` |
| `snd` | out | `snd_t` | |
| `done` | out | `std_logic` | Pulse; this is the renderer's `setup` |

Rules, as approved at the Stage 3 gate (ruling R53; the exact tables are the twin's, `tools/densha/game.py`):

- **Modes.** `M_CALIB` (waits for the park posture `sw = 0x03FF` and a new press of BTNC) → `M_DEPART` (120 frames, READY/GO, train held) → `M_RUN` → `M_APPROACH` (150 m or less to the stop line) → `M_SCORE` (180 frames) → `M_DEPART` for the next leg by itself, or `M_RESULT` after the last leg → `M_CALIB` on BTNC. `run_en` is '1' only in `M_RUN` and `M_APPROACH`.
- **The stop is judged** when the train has stood for 60 frames with a brake applied (a notch or the emergency brake). Standing with the brakes released does not count, so a driver who stopped short can creep forward; but a train that has stood for 600 frames (10 s) is judged where it stands, brake or no brake. Tiers on the signed error in mm are open-decisions §3.7.
- **Overrun by 3 m or more.** At the last station it is BUFFER COLLISION and the game ends. At a through station the ATS brake comes on and stays on until the stop is judged (no points are taken for this), the stop is scored OVERRUN, and the game goes on from where the train stands.
- **Clock.** Counts down to the scheduled arrival in tenths, then counts up as lateness. Tier seconds are credited or debited at `M_SCORE`. At departure, earliness is discarded (an early train waits for its time) and lateness is carried; the next leg's time is then added. The clock runs only in `M_RUN` and `M_APPROACH`. The arrival time is the clock at the moment the train last came to a stand before it was judged (each time it stops in `M_APPROACH` the time is taken again); on time means that time is within 2.0 s of the schedule. Lateness of 1:30.0 is TIME OVER, except that a train judged at the last station has finished the course: its game ends with the rank its score earns, whatever the clock says.
- **Signals and ATS.** Green and a 95 km/h limit; yellow and 45 km/h from 600 m before a stop line. Overspeed is "displayed km/h above the limit". ATS trips (emergency-rate brake, 1,000 points, once per trip) at limit + 5 km/h on green, on entering the 150 m zone above 45, and at 50 or more inside it; it releases when the train is no longer overspeed.
- **Score.** Tier points per §3.7; 3,000 for on time and 2,000 for a leg with no gap-on-apply, no emergency dump while moving and no ATS trip, both paid only when the stop is PERFECT, GREAT or LATE; 100 per whistle sign sounded in its window. Rank from the total: A from 28,000, B from 20,000, C from 12,000, D from 5,000, otherwise E; a collision or time over is rank E. The crash flash and shake last the first 60 frames of `M_RESULT`.

### `seven_seg_mux`
| Port | Dir | Type | Meaning |
|---|---|---|---|
| `vw` | in | `view_t` | Uses mode, banner, `speed_bcd`, `dist_bcd`, `err_*`, `dock`, `overspeed`, `frame_ctr`, `p_notch`, `b_notch`, `sw(1..0)`, `score_bcd`, rank |
| `seg` | out | `std_logic_vector(6 downto 0)` | `CA..CG`, active-low |
| `dp` | out | `std_logic` | Active-low |
| `an` | out | `std_logic_vector(7 downto 0)` | Active-low, one digit at a time, 1 kHz per digit |

Builds on the course `leddec16` from Lab 4 (which scans four digits of hex); this one scans eight and adds the letters. Each digit has a 1 ms slot (40,000 cycles, the first 2,000 dark so no digit ghosts into the next), a full refresh every 8 ms, and all eight digits of a refresh come from one snapshot of `vw`. Left four digits: speed. Right four: metres to go; inside the docking window the error in cm behind `-` (short) or `o` (over); `o---` when past the window. Calibration shows the notch read-out, then `rEdy PASS`; the result shows the rank letter and the score (ruling R57).

### `audio_pwm`
| Port | Dir | Type | Meaning |
|---|---|---|---|
| `snd` | in | `snd_t` | |
| `aud_bit` | out | `std_logic` | Logical audio bit |

A 10-bit PWM at 40 MHz / 1,024 = 39,062.5 Hz, which is also the sample rate. Eight voices from 20-bit phase accumulators, no multiplier: two horn squares (F#4, B4), overspeed warble, power-cut pip, one-shot blip/chirp, noise hiss from a 16-bit LFSR, jingle melody and bass. Peak amplitudes sum to 503 of 511, asserted at elaboration, so the mix cannot clip. While the horn sounds the warning voices (overspeed, power cut, and the blip/chirp one-shot) are muted; the hiss and the jingle are not. In reset `aud_bit` is '1' (the pin released, which is where the pull-up already holds it) and after reset the output bias ramps down from full scale to mid-scale over 52 ms with the voices muted, so neither power-up nor a reset makes a thump (ruling R62). The hiss is a 23-bit LFSR, which repeats only every 215 s. Tables live in a generated package `src/audio_pkg.vhd` (ruling R57).

`densha_top` does the pin: `AUD_PWM <= '0' when aud_bit = '0' else 'Z';` — the board's filter input must never be driven high (reference manual §15). `AUD_SD` is tied to '1'. Whether `AUD_SD` really is an active-low shutdown is from general knowledge, not the manual, and is on the Stage 6 bench checklist.

### `densha_top` — board pins
`CLK100MHZ`, `CPU_RESETN`, `SW[15:0]`, `BTNC`, `BTNU`, `LED[15:0]`, `LED16_R`, `LED17_R`, `VGA_R[3:0]`, `VGA_G[3:0]`, `VGA_B[3:0]`, `VGA_HS`, `VGA_VS`, `CA..CG`, `DP`, `AN[7:0]`, `AUD_PWM`, `AUD_SD`. Pin locations come from `/home/opc/ene/materials/cpe487_project/Nexys-A7-100T-Master.xdc` and nowhere else. `BTND` is unassigned in v1 and is not a port.

---

## 7. The projection — how a flat track becomes a picture without dividing

Camera: on the track centreline at `pos_mm`, looking straight ahead. Horizon at screen row `HORIZON_Y = 240`, vanishing point at column `CX = 400`.

For a screen row `y > 240`, let **`r = y − 240`** (1..259 inside the viewport: rows 241..499). Then for a point on the ground:

- **Depth** ahead of the camera: `z(r) = (FOCAL × CAM_H) / r`. For ground rows this division is done offline: `ZLUT[r]`, a ROM indexed by `r`. With `FOCAL × CAM_H = 2²⁰`, `ZLUT[r] = floor(2²⁰ / r)` mm, 21 bits: 1 049 m at `r = 1`, 150 m at `r = 7`, 4.0 m at `r = 259`. Floor, not round, so that the ROM and the object divide below agree on which row a depth belongs to.
- **Lateral scale**: a point `w` mm off the centreline lands `(w × r) >> log2(CAM_H)` pixels from `CX` (`>> 10` for the working camera). Linear in `r`, so every straight line along the track (rails, ballast edge, embankment edge, platform edge) is a straight line to the vanishing point, one multiply or one accumulator per line.

So **`r` is the scale of everything at that depth.** An upright object standing at depth `z` is drawn entirely at the scale `r` whose `ZLUT[r]` matches `z`: its width, height and lateral offset are all `(dimension × r) >> log2(CAM_H)`. Finding that scale for an object is done once per object in frame setup by a bit-serial divide: `r_q = 2²⁴ / z`, which is `r` with four fractional bits, so every size and offset is `(dimension × r_q) >> (log2(CAM_H) + 4)` and objects grow smoothly instead of a row at a time. Only the object's foot snaps to a whole row (`r_q >> 4`). The divide needs `z > 2048 mm` for a 13-bit quotient; nearer objects are culled before it runs, and so are objects too far to be worth a pixel. An object's foot must land on the ground row whose `ZLUT` depth brackets it; a test pins the agreement between the divide and the ROM for every depth in range.

Moving things:

- **Sleepers:** a row shows a tie when chosen bits of `ZLUT[r] + pos_mm` match. Tie pitch is a power of two in mm (2¹¹ = 2.048 m, tie 512 mm long), so "modulo" is a bit-select.
- **Grass bands:** the embankment alternates two greens on a larger power-of-two pitch by the same bit-select. This is the main speed cue outside the track bed (ruling R21).
- **Catenary poles:** same idea at a larger power-of-two pitch, placed by frame setup.
- **Raised surfaces** (the platform top): a plane at height `h` above the rails behaves like the ground seen from a camera `CAM_H − h` high. Choose `h` so that `CAM_H − h` is a power of two (platform at half the camera height) and its depth is just `ZLUT[r] >> 1`.

Two hazards, and their approved answers: ties near the horizon alias once one row spans more than half a tie pitch, so below `R_TIE_MIN = 32` the bed is drawn in one fixed blend colour and ties are not sampled; an object's whole-row `r` is coarse near the horizon, which is what the fractional `r_q` above is for.

The route table holds **five platforms** (origin, a passed local, stop 1, a passed local, stop 2), each with a `stopping` flag, and the **whistle signs**. Only stopping platforms carry the chevron stop line. `pos_mm` is unsigned and a game starts at 0, so the origin's stop line is at 0 and nothing on the route sits behind it. One platform is drawn at a time: the first whose far end is still ahead.

**The stop sight (ruling R25).** The stop line itself is at depth 0 when the train is on it, which is under the camera and can never be seen. So the thing the driver aims at is painted `STOP_SIGHT_Z = 6000 mm` beyond the stop line: a **stop bar** across the track bed (ground plane; red on the ballast, white between the rails, depth within ±150 mm inclusive, drawn with comparators against edges line setup already has) and the platform chevrons at the same depth. The HUD draws a fixed **sight**: a gold bracket on each side of the track bed, standing on the ballast inside both the ballast edge and the platform face (so it is on ballast on the platform side too), whose top and bottom arms are at the rows where the bar's edges sit when the error is ±300 mm (the far arm is the first row whose depth is inside the window, so a bar at exactly +300 mm touches it). The bar wholly inside the sight is a PERFECT stop; a metre of error is about 30 rows. The sight rows are computed offline from `STOP_SIGHT_Z` and the camera and live in `consts.py`. The sight is drawn in `M_APPROACH` and `M_SCORE`; the bar and chevrons exist only at stopping platforms.

`FOCAL`, `CAM_H`, the gauge, pitches and object sizes are tunable for the look, provided `FOCAL × CAM_H` and every pitch stay powers of two. **Working camera (ruling R24): `FOCAL = 1024`, `CAM_H = 1024`, platform top at 512 mm.** The camera is a `consts.py` choice and every render test runs under all three candidate cameras, so changing it is a one-line edit.

---

## 7a. The look pipeline: what the pixel path may use (ruling R34)

> **Superseded in part by ruling R37 (2026-11-25).** The 3D view is now drawn by a polygon engine into a block-RAM frame buffer; its contract becomes §7b when the Stage 0b design is approved. Of this section, the rows for texture ROMs, colour and dither, and fog remain as building blocks; the rows for sprite slots, wall slots and solid boxes are no longer the plan. The scanline renderer of §6 and §7 remains as the HUD layer, the sky layer and the fallback picture.

Frozen 2026-11-25 from the Stage 1 coder's feasibility report for 40 MHz on the XC7A100T-1. Timing figures are engineering estimates until the Stage 5 Vivado report; the forms below were chosen to leave wide margin. The twin may draw nothing that needs more than this.

| Primitive | Allowed form | Not allowed |
|---|---|---|
| Texture ROM | Inferred synchronous block-RAM ROM with an output register, power-of-two width and height (wrap is a bit select). `v` is a line register; `u` is the top bits of a registered per-pixel accumulator (`acc += step` each column). 2 stages. | Per-pixel multiply or divide to form an address |
| Mip level | Chosen in line setup (ground) or frame setup (sprites) as high address bits. | Per-pixel mip choice |
| Filtering | 4-tap bilinear on at most 2 samplers (the ground planes), by two dual-ported copies of the ROM; fractions of 3 bits or fewer; the vertical fraction is a line register. 2-tap horizontal elsewhere. Which is used is picked from the Stage 0b look sheet. | Bilinear on sprite slots |
| Vertical walls (solid objects) | At most 4 wall slots per row, each a vertical face at a fixed lateral distance `X` running along the track (the platform face, the side of a building, a fence, a bridge pier). One shared per-camera ROM `RECIP[k]` (reciprocal of the column offset). Per slot, two registered DSP multiplies **in parallel**: depth `z = (X × RECIP[k]) >> n`, and height from `((r × X) × RECIP[k]) >> n`, where `r × X` is a line register computed in line setup. The face is drawn where `z` and height fall inside the object's extent; texture `u = z + pos_mm`, `v` = height. | Multiplies in series; a wall that is not parallel to the track |
| Solid boxes | A building, shelter or platform is an axis-aligned box made from the three plane primitives: its front (a rectangle at constant depth, drawn as an opaque sprite slot), its track-facing side (a wall slot), and a top or underside where the eye can see it (a horizontal plane at a height whose ratio to `CAM_H` is a power of two, read through `ZLUT`). All three are perspective-correct with no per-pixel divide. | Rotated or sloped faces; arbitrary polygon meshes; a depth buffer |
| Sprites | At most 8 slots. Per slot: two column comparators, one `u` accumulator, one ROM port, about 54 bits of line registers; `v` advances by a line-to-line accumulator; the left-clip start value comes from frame setup. Texels are 4-bit indexed with a 16-entry palette per texture; index 0 is transparent. Frame setup sorts slots by depth; the pixel path has a fixed-priority mux. | More than 8 slots; direct-colour sprites; per-pixel scale |
| Fog | Once, after the layer mux, with the 4-bit factor of the winning layer: `c + (((fog − c) × f) >> 4)` per channel, arithmetic shift (floor). Factor is per row for ground, per object for sprites. | Fog per layer; per-pixel fog factor |
| Colour and dither | 6-bit internal channels. Ordered 4×4 Bayer to the 4-bit DAC: `min(15, (c + (BAYER[row & 3][col & 3] >> 2)) >> 2)`. HUD colours are composited so they reach the DAC exactly. | 5-bit channels; any dither that changes with `frame_ctr` |
| Accumulators | One `u` accumulator per ground sampler and per sprite slot, plus the wall's. Each states its width and is loaded in line setup. | An accumulator that carries state from frame to frame |

Budgets: textures, sprites and tables together use at most **64 RAMB36** (of 135; ceiling 96 by ruling only); at most **16 DSP** multipliers in the renderer; `RENDER_LATENCY` at most 8; line setup at most 240 cycles; frame setup at most 16,896 cycles including the sprite sort. Every ROM and multiply is written as plain VHDL that the tools infer (an array constant with a registered read; `*` between registers) so that `nvc` simulates exactly what is synthesised. No vendor primitives or IP in `densha_render`.

---

## 7b. The 3D engine (rulings R37, R40) — contract

Frozen 2026-11-25 at the Stage 0b design gate. Resource and timing figures are estimates until the Stage 1b synthesis check on Master's PC; cycle and pixel counts are asserted by the twin.

**Place in the design.** Between `view_t` and the pixel. Each frame: the scene is built from the route tables and `vw.pos_mm`; the engine renders it into the back buffer; buffers swap at `frame_tick`; scan-out reads the front buffer at `((row − 80) >> 1, col >> 1)`, shows the scanline sky where the buffer holds the key, smooths the doubled pixels (odd columns take the mean of their two neighbours, `(a + b + (row & 1)) >> 1` per channel, a key neighbour first replaced by the sky pixel; horizontal only, ruling R44), and puts the scanline HUD on top. The picture is one frame behind `view_t`. A stopped train renders the same buffer every frame.

**Camera and route.** The eye is 1,800 mm above the rails (ruling R44). The camera pose (position on the centreline and heading) is a function of `pos_mm` alone, read from a route centreline table; `view_t` gains no field. The 3D camera has its own constants (eye height, focal length), separate from the flat renderer's.

| Stage | Format and rule |
|---|---|
| Model vertex (ROM) | `x, y, z` signed 18-bit mm (ground segments are 64 m long, far grass 126 m wide, so its outer edge stays inside 18 bits when bent on the curve; each ground segment runs on under the next by 128 mm near and 1,024 mm far, which closes one-pixel cracks); `u, v` unsigned 12.4 texels |
| Instance transform | translation, x-mirror, and a yaw rotation by a quarter-wave sine ROM (1,025 × 15 bits) with quadrant logic (4 multiplies). Present from the first milestone, so a curve is data, not a redesign |
| Camera space | `x` s18, `y` s16, `z` s20, mm |
| Near clip | at `Z_NEAR` = 2048 mm; intersection parameter a 16-bit fraction from the shared divider; attributes interpolated by it |
| Reciprocal depth | `rz = floor(2^30 / z)`, unsigned 20-bit, from an unrolled restoring shift-subtract divider, one result per cycle, exact |
| Screen | `sx = CX·16 + ((x·rz) >> 17)` for focal 512, likewise `sy`; 4 subpixel bits; signed 21-bit with a guard band, proven per mesh at build time |
| Edges | exact integer DDA per edge (quotient and remainder of the subpixel deltas); rows stepped by adds. Top-left fill rule, samples at pixel centres. Both triangles on a shared edge walk the same canonical edge, so meshes are watertight |
| Depth | interpolated `1/w`; attribute accumulators are 56 bits and the per-pixel value is clamped to the range of the triangle's vertices; stored as 12 bits, exponent 4 and mantissa 8, monotone, with the exponent field stored plus one so that code 0 (the clear value) is never drawn; nearer wins; on a tie the first drawn wins and the draw order is fixed |
| Texture | `u/w`, `v/w`, `1/w` interpolated by adders; per pixel a normalising shift, a 2048×18 reciprocal ROM and two multiplies; error at most 0.25 texel, tested, provided a triangle's depth ratio is at most 32 and its texture span at most 528 texels (both enforced on the meshes at build time). Mip level per triangle. Textures 4 bits per texel with a 16-entry 18-bit palette, power-of-two sizes; index 0 is transparent on cut-out triangles |
| Shade and fog | a 4-bit shade per triangle baked from its normal, less 0 to 2 steps from a 4×6 table indexed by the instance's 2-bit tone and the triangle's patch class; fog factor (4 bits) from a table on the stored depth; one blender, `c + (((fog − c) × f) >> 4)`; at factor 15 the pixel is written as the fog colour `0x8AB` exactly, bypassing the blender and the dither |
| Write | ordered dither to 12-bit RGB at buffer coordinates; colour `0x000` is the empty key, so a drawn `0x000` is written as `0x001` |

**Buffers.** 400×210. Two colour buffers of 12 bits and one depth buffer of 12 bits, 30 RAMB36 each, 90 in all, which holds only with this lane mapping per buffer: 9 bits as 4K×9 (21 blocks), 2 bits as 16K×2 (6), 1 bit as 32K×1 (3). Stage 1b writes the memories so that this mapping is what is inferred and checks it in the synthesis report. Every memory is simple dual-port: one write port, one registered read with an output register, written as plain VHDL the tools infer. No memory has two writers, and nothing depends on reading and writing one address in the same cycle. The engine clears the back colour buffer to the key and the depth buffer to 0 together, one word per cycle through each memory's own write port (84,000 cycles). Scan-out never writes: a front buffer that is shown twice shows the same picture twice (ruling R54). The depth read-compare-write pipeline is drained at each change of triangle; an assertion checks no two in-flight addresses are equal.

**Additions from Stage 0b M4 (ruling R51).** (1) The track curves: the centreline table gives position and heading per 8,192 mm entry, the pose interpolates both, instances are offset at right angles to the heading, and the sky layer pans its hills and clouds with heading. `view_t` and the game logic are unchanged. (2) Wires are a second primitive: a screen-space line one buffer pixel wide at any depth, depth-tested and fogged like a triangle pixel. (3) Signal lenses are emissive: their colour is written exactly, bypassing shade, fog and dither. (4) There is no horizon curtain: below the horizon the sky layer is exactly the fog colour, and the ground is closed at the geometry (overlapping ground levels, near-clip points computed from the inside vertex, ground vertices saturated to the camera-x format), tested by sweeps that find no key pixel below the horizon. (5) The sky (gradient, clouds, two hill layers) and the HUD face (24×32 two-bit numerals, pill banners) are full-resolution scanline layers with their own line setup, outside the frame buffer.

**The engine in VHDL (Stage 1b; ruling R59).** Entities are `src/gpu_*.vhd`: `gpu_engine` (job sequencer and phase counters), `gpu_scene`, `gpu_vertex`, `gpu_trifetch`, `gpu_clip`, `gpu_setup`, `gpu_raster`, `gpu_pixel`, `gpu_fb`, `gpu_scanout`, `gpu_sky`, the HUD (`gpu_hud` and its units in `src/gpu_k_hud_*.vhd`, Stage 5c; `gpu_face` until the switch-over, ruling R136), the units `gpu_div`, `gpu_div_rz`, `gpu_mul`, `gpu_trig`, one generated memory entity per memory (`gpu_mem_<name>`), and `gpu_video` on top, which holds `densha_render` and the engine. The files carry a layer letter (`src/gpu_a_const_pkg.vhd` … `src/gpu_g_raster.vhd`) so that they analyse in name order; entity names have no letter. `gpu_a_const_pkg`, `gpu_c_rom_pkg`, `gpu_d_mems` and `scripts/synth_gpu_expect.tcl` are generated by `tools/gen_vhdl_gpu.py` from the twin and a test fails if they are stale. A pixel's buffer write is 16 stages after it leaves the rasteriser, inside the 16 drain cycles the cost model charges, so a job ends with the buffer complete; the palette latch (16 entries) is in `gpu_pixel` (ruling R65). The synthesis top of the engine is `gpu_core` (`gpu_engine`, `gpu_frameseq`, `gpu_fb`). `gpu_scene` has its own four multipliers, so the engine uses 31 DSP48E1 (limit 64; 33 with `densha_render`'s two), and `gpu/resources.py` counts what the VHDL instantiates, held by a test that parses every `gpu_mul` instance. The heading is latched at the end of the scene phase, so it is steady when the job ends. `gpu_video` has `densha_render`'s ports with the same types and the same `RENDER_LATENCY`, plus `frame_tick` (from `vga_timing`; it starts each engine job and swaps the buffers when the job has finished); generics `G_3D` (true; false gives `densha_render` alone, the fallback), `G_FLAT` (false; simulation memory form), and the test-only `G_LIMIT` and `G_STALL`, whose defaults the synthesis script checks (ruling R69). The camera pose is computed in the last cycles of the clear (position latched 20 cycles before the clear ends), the drop scan starts reading the list three cycles before the scene phase ends, and a frame-buffer write in the cycle of a swap goes to the buffer that is the back buffer after it. The sum of the phase counts equals the cycles from job start to job done for every job, the empty list included (ruling R68). After the blind review (rulings R71, R75): the vertex cache (320 × 150 bits, three asynchronous reads), its flags and the fetch queue are stored as packed vectors with `ram_style "distributed"`, 760 LUT-RAM primitives by the table; triangle setup's wide multipliers are 32×25 and 32×29 (14 DSPs), with the operand ranges asserted; small products (texel and fog blends, shade, sky tint) are LUT multiplies marked `use_dsp "no"`; `rst` returns the engine, the clear, the scene, draw, vertex, raster and pixel control to idle, so nothing of an old job runs on after reset; when the next list entry is late (only after the drop rule fires) the engine waits in a state of its own, and the waiting cycles are charged to the drop phase in the twin; the frame sequencer starts a job only when the engine is not busy. Test-only generics, all checked by the synthesis script to ship at their defaults: `G_FLAT`, `G_LIMIT`, `G_STALL`, `G_EMPTY`, `G_HEAD_SLOW`. One known untested case: the term of the scene's `empty` flag that covers a list whose only entry is written in the scene phase's last cycle, which the route cannot produce. Units run one at a time on start/done pulses, exactly as the twin charges them, so the cycle count of every phase of a frame is asserted equal to the twin's. Transformed vertices of the current instance are kept in a vertex cache in distributed RAM (320 entries of about 150 bits, read at three places a cycle, about 3,000 LUTs as `gpu/resources.py` counts it; not block RAM). Each multi-block memory is written as one array per block in the shape of `gpu/resources.py`, so the tools cannot choose another mapping; a generic swaps in a single array for simulation speed, with a test that the two forms are equivalent and one whole frame simulated on the block form. `densha_render` gains generics `G_3D` (default false) and `G_SKIP_LINE`, inputs `ext_scene`, `ext_face`, `ext_face_on` and output `vw_cur`; with the defaults it is unchanged, and `gpu_video` with `G_3D = false` is the fallback build. The engine job starts at `frame_tick` (after the swap, if the last job finished), clears for 84,000 cycles, then latches the position from `vw_cur`, so the 3D picture is exactly one frame behind the HUD. From Stage 5c (rulings R133 to R136) `gpu_hud` is the picture's last stage: `densha_render` (its `G_HUD2`) gives the base (the strip's sky, the view, the doors), and the HUD draws everything else over it, the sight included. Its state steps once a frame at row 612 (`HUD_STEP_ROW`), after the view latch's window closes, and the syncs are delayed by its 18 remaining stages (`docs/s5c/design.md` sections 22.6 to 22.9).

**Scene build.** Reads a section ROM (one kind per 64 m of route), a lineside instance ROM with a bucket index, the centreline table, and per-model far depths past which a model is not emitted. The cost model charges 2 cycles for each candidate tested and not emitted.

**Limits, all asserted.** At most 1,536 triangles set up per frame; the per-model far depths are set so that the route never exceeds it (asserted on a sweep every 4 m). The safety net behind that is the drop rule: while the count is over the limit, the farthest droppable instance is removed whole, found by a linear scan of the instance list with a strict compare (the first maximum wins); the ground and the sleepers are never dropped. Its storage and cycles are charged in the cost model (ruling R54). At most 1,024 rasterised; this one has no drop rule and is held by a sweep of the whole route in the tests. **Overrun is safe by construction:** buffers swap at `frame_tick` only if the engine has finished the back buffer; if it has not, the front buffer is shown again and the engine carries on (a repeated frame, never a torn one). The twin asserts this never happens on the route. Clear, scene build, geometry and rasterising for the worst frame finish within 600,000 of the frame's 663,168 cycles (measured worst on a 4 m sweep of the route: 482,752 once the vertex pipeline's latency and skipped records are charged, ruling R65; 478,352 before, with the cost model of `tools/densha/gpu/consts.py`: clear 84,000; triangle set-up 52 cycles each, serial, from seven parallel restoring dividers, three 2-DSP and two 4-DSP multipliers; a rejected triangle 7; a near-clip divide 20; a placed candidate 6; each instance 8). At most one pixel is written per cycle. Buffers 90 RAMB36; textures, meshes and tables at most 32, counted per memory by its depth-by-width configuration in RAMB18 halves, two to a RAMB36, and not by total bits (rulings R54, R58; the table is `tools/densha/gpu/resources.py`: 60 halves = 30 RAMB36, including the 512 × 89 instance-list RAM); texels are in two banks by row parity with both ports of each bank reading columns `u` and `u + 1`, so bilinear filtering reads its four texels in one cycle, and a triangle's 16 palette entries are latched at set-up; at most 64 DSP multipliers. No `/`, `mod`, `rem`; every divide is one of the two units above.

**The twin** models every unit bit-exactly (each divider bit, the DDA, accumulator rounding, triangle order), integer only and width-checked, in `tools/densha/gpu/` with its own constants file. The flat picture's path is not touched; a test pins its four dump hashes.

---

## 8. Screen layout

| Band | Rows | Contents |
|---|---|---|
| Aero visor | 0..79 | Signal aspect, station name, clock, score |
| Viewport | 80..499 | Sky 80..239, horizon 240, ground 241..499 |
| Dashboard shelf | 500..599 | Power and brake notch brackets, speed, status tags |

Text is drawn on a cell grid from one 8×8 glyph ROM, pixel-doubled (16 px cells, 50 columns) for HUD text and quadrupled for banners. The glyph ROM and all strings live in distributed ROM (LUTs). Block RAM is used only as read-only texture, sprite and table ROM (§7a); there is no framebuffer. The font is either drawn for this project or a public-domain one; its source is stated in the file that holds it.

Colours are the 12-bit values in `docs/direction.md` §2–3, named in `consts.py`. All HUD units are km/h and metres; the "MPH" in the direction mock-up is superseded.

---

## 9. One source of truth, and the twin

- Every number that both the twin and the VHDL need (timing, units, the notch table, colours, layout, route, ZLUT, font, strings) is defined once, in `tools/densha/consts.py`. From Stage 1 a generator writes `src/densha_const_pkg.vhd` from it. Nobody types the same constant twice.
- Tuning the game means editing that one file and regenerating. It is deliberately the easiest file in the project to read.
- The twin's hardware path is written in the same three phases as §6 (`frame_setup`, `line_setup`, pixel stage), uses only integers with declared widths, and treats overflow as an error, not as Python quietly growing the number.
- Division, floats and `math` are legal in exactly one place: the offline table builder. A test enforces that.

---

## 10. Where the code comes from

The course requires starting points and AI use to be cited (project README, `materials/cpe487_project/Projects_README_CPE487-Fall2026.md`). The lineage is real and is recorded as it happens:

- `vga_timing` descends from the course `vga_sync` (Lab 3); `clk_wiz_0` is the course wrapper with two generics changed; `seven_seg_mux` descends from `leddec16` (Lab 4); the tone dividers in `audio_pwm` descend from `tone` (Lab 5).
- Each of those files carries a header naming its starting point and what changed.
- AI-drafted code is cited as such in the final README, and `docs/HANDOVER.md` keeps the running list of which files were drafted by which session, so that the citation is written from a record and not from memory.
