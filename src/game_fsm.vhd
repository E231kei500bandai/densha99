-- game_fsm: the rules step, once per frame after physics (architecture §6; ruling R53).
--
-- Drafted with generative AI (Claude Opus, Stage 3 coder session) for the
-- CPE 487 final project. Starting point: none (no course lab has a game state
-- machine of this kind). Twin: tools/densha/game.py, stage for stage.
--
-- On `step` (ignored while a step is running) the inputs are latched and:
--   S_GEO    dist = STOP(leg) - pos_mm (signed 25), e = -dist, |e|; in the running
--            modes acc += FRAME_CYCLES and, at TENTH_CYCLES, one tick toward late
--   S_BURST  in M_DEPART / M_SCORE up to TICKS_PER_STEP pending ticks, one a cycle
--   S_RULE   modes, ATS, the stand count, judging, scoring, flags (one cycle)
--   S_VIEW   dist and |e| of the new leg; the multiply operands
--   S_MUL    metres = dist * DIV1000_K >> 33, cm = min(|e|, DOCK) * DIV10_K >> 27 (R146: rounded down)
--   S_BCD    three bin2bcd started together (12/4, 8/3, 20/6)
--   S_WAIT   on the score converter's done: vw, snd and the controls are
--            registered and done pulses
-- Step to done is 28 + n cycles, n the pending ticks applied (at most 16):
-- at most 44 of the 4 096 budget (architecture §2).
-- The clock is sign-magnitude: clk_late and a BCD magnitude M SS T. A tick toward
-- late counts the magnitude down while early and up while late; 0:00.0 becomes
-- late 0:00.1. A credit is the inverse.
-- Unreachable bounds are asserted at elaboration instead of being clamped: the
-- clock magnitude stays below 9:59.9, the score below 2^20, metres below 4 096.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;

entity game_fsm is
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;
    step       : in  std_logic;
    sw         : in  std_logic_vector(15 downto 0);
    btnc       : in  std_logic;
    btnu       : in  std_logic;
    p_notch    : in  unsigned(2 downto 0);
    b_notch    : in  unsigned(3 downto 0);
    eb_armed   : in  std_logic;
    eb_dump    : in  std_logic;
    gap_mask   : in  std_logic_vector(15 downto 0);
    vel        : in  unsigned(25 downto 0);
    pos_mm     : in  unsigned(23 downto 0);
    speed_bcd  : in  unsigned(11 downto 0);
    power_cut  : in  std_logic;
    frame_ctr  : in  unsigned(7 downto 0);
    run_en     : out std_logic;
    pos_clr    : out std_logic;
    ats_brake  : out std_logic;
    strobe_en  : out std_logic;
    vw         : out view_t;
    snd        : out snd_t;
    done       : out std_logic
  );
end entity;

architecture rtl of game_fsm is
  constant DIST_BITS  : natural := 25;
  constant ACC_BITS   : natural := 23;
  constant PEND_BITS  : natural := 12;
  constant SCORE_BITS : natural := 20;
  constant DM_BITS    : natural := 22;      -- metres operand: dist < 2^22
  constant DISTM_BITS : natural := 12;
  constant CM_BITS    : natural := 8;
  constant CMA_BITS   : natural := 12;      -- min(|e|, DOCK_MM)
  constant K_BITS     : natural := 24;

  -- the stop lines of the stopping platforms after the origin
  function stop_at(n : natural) return natural is
    variable k : natural := 0;
  begin
    for i in 1 to ROUTE_STOP_LINE'high loop
      if ROUTE_STOPPING(i) = 1 then
        if k = n then
          return ROUTE_STOP_LINE(i);
        end if;
        k := k + 1;
      end if;
    end loop;
    return 0;
  end function;

  function stop_count return natural is
    variable k : natural := 0;
  begin
    for i in 1 to ROUTE_STOP_LINE'high loop
      if ROUTE_STOPPING(i) = 1 then
        k := k + 1;
      end if;
    end loop;
    return k;
  end function;

  -- tenths to BCD M SS T by repeated subtraction (constants only)
  function tenths_bcd(t_in : natural) return unsigned is
    variable t, m, s1, s0 : natural := 0;
  begin
    t := t_in;
    while t >= 600 loop t := t - 600; m := m + 1; end loop;
    while t >= 100 loop t := t - 100; s1 := s1 + 1; end loop;
    while t >= 10 loop t := t - 10; s0 := s0 + 1; end loop;
    return to_unsigned(m, 4) & to_unsigned(s1, 4) & to_unsigned(s0, 4) & to_unsigned(t, 4);
  end function;

  function kmh_bcd3(k_in : natural) return unsigned is
    variable k, t, h : natural := 0;
  begin
    k := k_in;
    while k >= 100 loop k := k - 100; h := h + 1; end loop;
    while k >= 10 loop k := k - 10; t := t + 1; end loop;
    return to_unsigned(h, 4) & to_unsigned(t, 4) & to_unsigned(k, 4);
  end function;

  function max_leg return natural is
    variable m : natural := 0;
  begin
    for i in LEG_TENTHS'range loop
      if LEG_TENTHS(i) > m then m := LEG_TENTHS(i); end if;
    end loop;
    return m;
  end function;

  constant STOP0       : natural := stop_at(0);
  constant STOP1       : natural := stop_at(1);
  constant LATE_MAX_B  : unsigned(15 downto 0) := tenths_bcd(LATE_MAX_TENTHS);
  -- R140: the limit by index (0 straight, 1 curve, 2 brake zone)
  constant LIM_STR_B   : unsigned(11 downto 0) := kmh_bcd3(LIMIT_STRAIGHT_KMH);
  constant LIM_GREEN_B : unsigned(11 downto 0) := kmh_bcd3(LIMIT_GREEN_KMH);
  constant LIM_YEL_B   : unsigned(11 downto 0) := kmh_bcd3(LIMIT_YELLOW_KMH);
  constant OPEN_WIPE   : natural := 2 * WIPE_CENTRE;
  constant FX_FRAMES   : natural := 60;      -- the crash flash and shake (R56)
  constant POSTURE     : std_logic_vector(15 downto 0) := x"03FE";   -- R138: SW0 rests down
  constant GAP_THR     : std_logic_vector(15 downto 0) := x"FC00";
  constant GAP_BRK     : std_logic_vector(15 downto 0) := x"03FC";
  constant K1000       : unsigned(K_BITS - 1 downto 0) := to_unsigned(DIV1000_K, K_BITS);
  constant K10         : unsigned(K_BITS - 1 downto 0) := to_unsigned(DIV10_K, K_BITS);

  subtype tier_t is natural range 0 to 4;   -- PERFECT GREAT LATE SHORT OVERRUN
  constant T_PERFECT : tier_t := 0;
  constant T_GREAT   : tier_t := 1;
  constant T_LATE    : tier_t := 2;
  constant T_SHORT   : tier_t := 3;
  constant T_OVERRUN : tier_t := 4;

  -- BCD clock steps on M SS T (radix 10, 6, 10, 10)
  function bcd_inc(v : unsigned(15 downto 0)) return unsigned is
    variable r : unsigned(15 downto 0) := v;
  begin
    if r(3 downto 0) /= 9 then
      r(3 downto 0) := r(3 downto 0) + 1;
    else
      r(3 downto 0) := x"0";
      if r(7 downto 4) /= 9 then
        r(7 downto 4) := r(7 downto 4) + 1;
      else
        r(7 downto 4) := x"0";
        if r(11 downto 8) /= 5 then
          r(11 downto 8) := r(11 downto 8) + 1;
        else
          r(11 downto 8) := x"0";
          r(15 downto 12) := r(15 downto 12) + 1;   -- 9:59.9 is never reached (asserted)
        end if;
      end if;
    end if;
    return r;
  end function;

  function bcd_dec(v : unsigned(15 downto 0)) return unsigned is
    variable r : unsigned(15 downto 0) := v;
  begin
    if r(3 downto 0) /= 0 then
      r(3 downto 0) := r(3 downto 0) - 1;
    else
      r(3 downto 0) := x"9";
      if r(7 downto 4) /= 0 then
        r(7 downto 4) := r(7 downto 4) - 1;
      else
        r(7 downto 4) := x"9";
        if r(11 downto 8) /= 0 then
          r(11 downto 8) := r(11 downto 8) - 1;
        else
          r(11 downto 8) := x"5";
          r(15 downto 12) := r(15 downto 12) - 1;   -- callers never decrement 0:00.0
        end if;
      end if;
    end if;
    return r;
  end function;

  function rank_of(score : unsigned; crash, tover : std_logic) return unsigned is
    variable r : unsigned(2 downto 0) := to_unsigned(4, 3);
  begin
    if crash = '1' or tover = '1' then
      return r;
    end if;
    for i in 3 downto 0 loop
      if score >= to_unsigned(RANK_PTS(i), score'length) then
        r := to_unsigned(i, 3);
      end if;
    end loop;
    return r;
  end function;

  function tier_of(e : signed) return tier_t is
  begin
    if e <= to_signed(-(TIER_GREAT_MM + 1), DIST_BITS) then
      return T_SHORT;
    elsif e <= to_signed(-(TIER_PERFECT_MM + 1), DIST_BITS) then
      return T_GREAT;
    elsif e <= to_signed(TIER_PERFECT_MM, DIST_BITS) then
      return T_PERFECT;
    elsif e <= to_signed(TIER_GREAT_MM, DIST_BITS) then     -- R146: GREAT either side
      return T_GREAT;
    elsif e <= to_signed(TIER_LATE_MM, DIST_BITS) then      -- R145: LATE to 2 m
      return T_LATE;
    end if;
    return T_OVERRUN;
  end function;

  function tier_banner(t : tier_t) return banner_t is
  begin
    case t is
      when T_PERFECT => return BN_PERFECT;
      when T_GREAT   => return BN_GREAT;
      when T_LATE    => return BN_LATE;
      when T_SHORT   => return BN_SHORT;
      when others    => return BN_OVERRUN;
    end case;
  end function;

  function idx(leg : std_logic) return natural is            -- R152: the leg as an index
  begin
    if leg = '1' then return 1; else return 0; end if;
  end function;

  function stop_of(leg : std_logic) return signed is
  begin
    if leg = '1' then
      return to_signed(STOP1, DIST_BITS);
    end if;
    return to_signed(STOP0, DIST_BITS);
  end function;

  -- R140: the front of the train on a curve; within CURVE_WARN_MM before one or on it
  function on_curve(p : unsigned(23 downto 0)) return boolean is
  begin
    for k in CURVES'range(1) loop
      if p >= to_unsigned(CURVES(k, 0), 24) and p < to_unsigned(CURVES(k, 1), 24) then
        return true;
      end if;
    end loop;
    return false;
  end function;

  function curve_warn(p : unsigned(23 downto 0)) return boolean is
  begin
    for k in CURVES'range(1) loop
      if p >= to_unsigned(CURVES(k, 0) - CURVE_WARN_MM, 24) and p < to_unsigned(CURVES(k, 1), 24) then
        return true;
      end if;
    end loop;
    return false;
  end function;

  -- R143: 100 points a whole second early, at most EARLY_CAP_S; 0 when late.
  -- Seconds = M x 60 + S1 x 10 + S0 by shifts and adds; x 100 = x 64 + x 32 + x 4.
  function early_bonus(late : std_logic; arr : unsigned(15 downto 0)) return unsigned is
    variable sec : unsigned(9 downto 0);
    variable m, s1, s0 : unsigned(9 downto 0);
  begin
    if late = '1' then
      return to_unsigned(0, 20);
    end if;
    m := resize(arr(15 downto 12), 10);
    s1 := resize(arr(11 downto 8), 10);
    s0 := resize(arr(7 downto 4), 10);
    sec := shift_left(m, 6) - shift_left(m, 2) + shift_left(s1, 3) + shift_left(s1, 1) + s0;
    if sec > EARLY_CAP_S then
      sec := to_unsigned(EARLY_CAP_S, 10);
    end if;
    return shift_left(resize(sec, 20), 6) + shift_left(resize(sec, 20), 5) + shift_left(resize(sec, 20), 2);
  end function;

  function b(x : boolean) return std_logic is
  begin
    if x then return '1'; end if;
    return '0';
  end function;

  type seq_t is (S_IDLE, S_GEO, S_BURST, S_RULE, S_VIEW, S_MUL, S_BCD, S_WAIT);
  signal seq : seq_t := S_IDLE;

  -- latched inputs
  signal i_sw, i_gap : std_logic_vector(15 downto 0) := (others => '0');
  signal i_btnc, i_btnu, i_armed, i_dump, i_pc : std_logic := '0';
  signal i_p : unsigned(2 downto 0) := (others => '0');
  signal i_b : unsigned(3 downto 0) := (others => '0');
  signal i_vel : unsigned(25 downto 0) := (others => '0');
  signal i_pos : unsigned(23 downto 0) := (others => '0');
  signal i_spd : unsigned(11 downto 0) := (others => '0');
  signal i_fc  : unsigned(7 downto 0) := (others => '0');

  -- game state (twin St)
  signal mode_r    : mode_t := M_CALIB;
  signal leg_r     : std_logic := '0';
  signal wipe_r    : unsigned(9 downto 0) := (others => '0');
  signal mtimer_r  : unsigned(7 downto 0) := (others => '0');          -- max 255
  signal stand_r   : unsigned(5 downto 0) := (others => '0');          -- max 63
  signal still_r   : unsigned(9 downto 0) := (others => '0');          -- max 1 023
  signal mov_r     : std_logic := '0';                                 -- vel /= 0 last step
  signal acc_r     : unsigned(ACC_BITS - 1 downto 0) := (others => '0'); -- < 4 663 168
  signal late_r    : std_logic := '0';
  signal clk_r     : unsigned(15 downto 0) := (others => '0');         -- BCD M SS T
  signal pend_r    : signed(PEND_BITS - 1 downto 0) := (others => '0');
  signal arr_r     : unsigned(15 downto 0) := (others => '0');
  signal arr_late_r : std_logic := '0';                                -- R143
  signal oncur_r, cwarn_r : std_logic := '0';     -- R140: i_pos on / near a curve (S_GEO)
  signal passed_r, pass_ok_r : std_logic := '0';   -- R152: this leg's pass judged; on time
  signal pass_t_r  : unsigned(6 downto 0) := to_unsigned(PASS_BANNER_FRAMES, 7);  -- frames since
  signal score_r   : unsigned(SCORE_BITS - 1 downto 0) := (others => '0');
  signal ats_r, ovl_r, clean_r, crash_r, tover_r : std_logic := '0';
  signal tier_r    : tier_t := 0;
  signal horn_r    : std_logic_vector(WHISTLE'length - 1 downto 0) := (others => '0');
  signal rank_r    : unsigned(2 downto 0) := (others => '0');
  signal btnc_q    : std_logic := '1';
  signal btnu_q    : std_logic := '0';
  signal p_prev    : unsigned(2 downto 0) := (others => '0');
  signal b_prev    : unsigned(3 downto 0) := (others => '0');
  signal gap_prev  : std_logic_vector(15 downto 0) := (others => '0');
  signal ok_prev   : std_logic_vector(1 downto 0) := "00";
  signal jingle_r  : jingle_t := J_NONE;
  signal go_r, chirp_r, blip_r : std_logic := '0';

  -- geometry and the view pipeline
  signal dist_r  : signed(DIST_BITS - 1 downto 0) := (others => '0');
  signal e_r     : signed(DIST_BITS - 1 downto 0) := (others => '0');
  signal burst_n : natural range 0 to TICKS_PER_STEP := 0;
  signal vdist_r : signed(DIST_BITS - 1 downto 0) := (others => '0');
  signal ve_r    : signed(DIST_BITS - 1 downto 0) := (others => '0');
  signal vae_r   : unsigned(DIST_BITS - 1 downto 0) := (others => '0');
  signal dm_op   : unsigned(DM_BITS - 1 downto 0) := (others => '0');
  signal cm_op   : unsigned(CMA_BITS - 1 downto 0) := (others => '0');
  signal prod_m  : unsigned(DM_BITS + K_BITS - 1 downto 0) := (others => '0');
  signal prod_c  : unsigned(CMA_BITS + K_BITS - 1 downto 0) := (others => '0');

  signal bcd_start : std_logic;
  signal dm_bin    : unsigned(DISTM_BITS - 1 downto 0);
  signal cm_bin    : unsigned(CM_BITS - 1 downto 0);
  signal dm_bcd    : unsigned(15 downto 0);
  signal cm_bcd    : unsigned(11 downto 0);
  signal sc_bcd    : unsigned(23 downto 0);
  signal dm_done, cm_done, sc_done : std_logic;

  -- outputs
  signal vw_r     : view_t := VIEW_ZERO;
  signal snd_r    : snd_t := SND_ZERO;
  signal run_r, ats_o, strobe_r, done_r : std_logic := '0';
  signal clr_r    : std_logic := '1';
begin
  -- elaboration checks: the bounds that are asserted instead of clamped
  assert stop_count = 2 report "the route must have exactly two stops after the origin"
    severity failure;
  assert STOP0 < STOP1 and STOP1 < 2 ** 23 report "stop lines out of order or range"
    severity failure;
  assert STOP1 - (STOP0 - BRAKE_ZONE_MM) < 2 ** DM_BITS report "dist does not fit 22 bits"
    severity failure;
  assert max_leg <= (DEPART_FRAMES - 1) * TICKS_PER_STEP
    report "a leg's time does not drain inside M_DEPART" severity failure;
  assert TIER_TENTHS(0) <= (SCORE_HOLD - 1) * TICKS_PER_STEP
    and -TIER_TENTHS(4) <= (SCORE_HOLD - 1) * TICKS_PER_STEP
    report "a tier's time does not drain inside M_SCORE" severity failure;
  assert max_leg + TIER_TENTHS(0) < 5999 and LATE_MAX_TENTHS - TIER_TENTHS(4) < 5999
    report "the clock could pass 9:59.9" severity failure;
  assert 2 * (TIER_PTS(0) + PTS_EARLY_PER_S * EARLY_CAP_S + PTS_SMOOTH) + WHISTLE'length * PTS_HORN < 2 ** SCORE_BITS
    report "a game's score does not fit 20 bits" severity failure;
  assert DOCK_MM < 2 ** CMA_BITS report "cm operand" severity failure;
  assert STAND_FRAMES < 63 and STAND_FRAMES < STAND_MAX_FRAMES and STAND_MAX_FRAMES < 1023
    report "stand and still counter widths" severity failure;
  assert FX_FRAMES <= RESULT_HOLD and RESULT_HOLD < 255 report "mtimer width" severity failure;
  assert TENTH_CYCLES + FRAME_CYCLES < 2 ** ACC_BITS report "acc width" severity failure;
  assert LEG_TENTHS'length = 2 and TIER_PTS'length = 5 and TIER_TENTHS'length = 5
    and RANK_PTS'length = 4 and OVERSPEED_UV'length = 3 and ATS_UV'length = 3
    report "game table shape" severity failure;
  assert PTS_EARLY_PER_S = 100 and EARLY_CAP_S < 60 report "early_bonus is x 100 under a minute"
    severity failure;

  bcd_start <= '1' when seq = S_BCD else '0';
  dm_bin <= prod_m(DIV1000_S + DISTM_BITS - 1 downto DIV1000_S);
  cm_bin <= prod_c(DIV10_S + CM_BITS - 1 downto DIV10_S);

  u_dm : entity work.bin2bcd
    generic map (BIN_BITS => DISTM_BITS, DIGITS => 4)
    port map (clk => clk, rst => rst, start => bcd_start, bin => dm_bin, bcd => dm_bcd,
              done => dm_done);
  u_cm : entity work.bin2bcd
    generic map (BIN_BITS => CM_BITS, DIGITS => 3)
    port map (clk => clk, rst => rst, start => bcd_start, bin => cm_bin, bcd => cm_bcd,
              done => cm_done);
  u_sc : entity work.bin2bcd
    generic map (BIN_BITS => SCORE_BITS, DIGITS => 6)
    port map (clk => clk, rst => rst, start => bcd_start, bin => score_r, bcd => sc_bcd,
              done => sc_done);

  process (clk)
    variable v_acc   : unsigned(ACC_BITS - 1 downto 0);
    variable v_late  : std_logic;
    variable v_clk   : unsigned(15 downto 0);
    variable m       : mode_t;
    variable v_mode  : mode_t;
    variable v_leg   : std_logic;
    variable v_wipe  : unsigned(9 downto 0);
    variable v_stand : unsigned(5 downto 0);
    variable v_still : unsigned(9 downto 0);
    variable v_pend  : signed(PEND_BITS - 1 downto 0);
    variable v_score : unsigned(SCORE_BITS - 1 downto 0);
    variable v_ats, v_ovl, v_clean, v_crash, v_tover : std_logic;
    variable v_arr   : unsigned(15 downto 0);
    variable v_arr_late : std_logic;
    variable ovr45   : boolean;
    variable v_tier  : tier_t;
    variable v_horn  : std_logic_vector(WHISTLE'length - 1 downto 0);
    variable v_rank  : unsigned(2 downto 0);
    variable v_jingle : jingle_t;
    variable v_go, v_chirp : std_logic;
    variable v_passed, v_pass_ok : std_logic;
    variable v_pass_t : unsigned(6 downto 0);
    variable btnc_rise, btnu_rise, moving, brake_on, yel, ovr, ats_hi, trip : boolean;
    variable ok_now  : std_logic_vector(1 downto 0);
    variable t       : tier_t;
    variable good    : boolean;
    variable vd, ve  : signed(DIST_BITS - 1 downto 0);
    variable a       : unsigned(DIST_BITS - 1 downto 0);
    variable running, calib, judged, result, vyel, vovr, dock, vcur : boolean;
    variable v       : view_t;
    variable s       : snd_t;
    variable ats_out : std_logic;
  begin
    if rising_edge(clk) then
      done_r <= '0';
      if rst = '1' then
        seq <= S_IDLE;
        i_sw <= (others => '0'); i_gap <= (others => '0');
        i_btnc <= '0'; i_btnu <= '0'; i_armed <= '0'; i_dump <= '0'; i_pc <= '0';
        i_p <= (others => '0'); i_b <= (others => '0'); i_vel <= (others => '0');
        i_pos <= (others => '0'); i_spd <= (others => '0'); i_fc <= (others => '0');
        mode_r <= M_CALIB; leg_r <= '0';
        wipe_r <= (others => '0'); mtimer_r <= (others => '0'); stand_r <= (others => '0');
        still_r <= (others => '0'); mov_r <= '0';
        acc_r <= (others => '0'); late_r <= '0'; clk_r <= (others => '0');
        pend_r <= (others => '0'); arr_r <= (others => '0'); arr_late_r <= '0';
        oncur_r <= '0'; cwarn_r <= '0';
        passed_r <= '0'; pass_ok_r <= '0'; pass_t_r <= to_unsigned(PASS_BANNER_FRAMES, 7);
        score_r <= (others => '0'); ats_r <= '0'; ovl_r <= '0'; clean_r <= '0';
        crash_r <= '0'; tover_r <= '0'; tier_r <= 0; horn_r <= (others => '0');
        rank_r <= (others => '0'); btnc_q <= '1'; btnu_q <= '0';
        p_prev <= (others => '0'); b_prev <= (others => '0'); gap_prev <= (others => '0');
        ok_prev <= "00"; jingle_r <= J_NONE; go_r <= '0'; chirp_r <= '0'; blip_r <= '0';
        dist_r <= (others => '0'); e_r <= (others => '0'); burst_n <= 0;
        vdist_r <= (others => '0'); ve_r <= (others => '0'); vae_r <= (others => '0');
        dm_op <= (others => '0'); cm_op <= (others => '0');
        prod_m <= (others => '0'); prod_c <= (others => '0');
        vw_r <= VIEW_ZERO; snd_r <= SND_ZERO;
        run_r <= '0'; clr_r <= '1'; ats_o <= '0'; strobe_r <= '0';
      else
        case seq is
          when S_IDLE =>
            if step = '1' then
              i_sw <= sw; i_btnc <= btnc; i_btnu <= btnu; i_p <= p_notch; i_b <= b_notch;
              i_armed <= eb_armed; i_dump <= eb_dump; i_gap <= gap_mask; i_vel <= vel;
              i_pos <= pos_mm; i_spd <= speed_bcd; i_pc <= power_cut; i_fc <= frame_ctr;
              seq <= S_GEO;
            end if;

          when S_GEO =>
            -- geometry of the current leg
            vd := stop_of(leg_r) - signed(resize(i_pos, DIST_BITS));
            dist_r <= vd;
            e_r <= -vd;
            -- the running clock
            if mode_r = M_RUN or mode_r = M_APPROACH then
              v_acc := acc_r + to_unsigned(FRAME_CYCLES, ACC_BITS);
              if v_acc >= to_unsigned(TENTH_CYCLES, ACC_BITS) then
                acc_r <= v_acc - to_unsigned(TENTH_CYCLES, ACC_BITS);
                if late_r = '1' then
                  clk_r <= bcd_inc(clk_r);
                elsif clk_r = 0 then
                  late_r <= '1';
                  clk_r <= x"0001";
                else
                  clk_r <= bcd_dec(clk_r);
                end if;
              else
                acc_r <= v_acc;
              end if;
            end if;
            oncur_r <= b(on_curve(i_pos));                 -- registered off the rule path
            cwarn_r <= b(curve_warn(i_pos));
            burst_n <= 0;
            seq <= S_BURST;

          when S_BURST =>
            if (mode_r = M_DEPART or mode_r = M_SCORE or mode_r = M_RUN or mode_r = M_APPROACH)
               and pend_r /= 0                          -- R152: the pass credit rolls in running
               and burst_n < TICKS_PER_STEP then
              if pend_r > 0 then                        -- credit: toward early
                if late_r = '0' then
                  clk_r <= bcd_inc(clk_r);
                else
                  v_clk := bcd_dec(clk_r);
                  clk_r <= v_clk;
                  if v_clk = 0 then
                    late_r <= '0';
                  end if;
                end if;
                pend_r <= pend_r - 1;
              else                                       -- debit: toward late
                if late_r = '1' then
                  clk_r <= bcd_inc(clk_r);
                elsif clk_r = 0 then
                  late_r <= '1';
                  clk_r <= x"0001";
                else
                  clk_r <= bcd_dec(clk_r);
                end if;
                pend_r <= pend_r + 1;
              end if;
              burst_n <= burst_n + 1;
            else
              seq <= S_RULE;
            end if;

          when S_RULE =>
            m := mode_r;
            v_mode := m; v_leg := leg_r; v_wipe := wipe_r; v_stand := stand_r;
            v_still := still_r;
            v_acc := acc_r; v_late := late_r; v_clk := clk_r; v_pend := pend_r;
            v_arr := arr_r; v_arr_late := arr_late_r; v_score := score_r;
            v_ats := ats_r; v_ovl := ovl_r; v_tier := tier_r; v_clean := clean_r;
            v_horn := horn_r; v_crash := crash_r; v_tover := tover_r; v_rank := rank_r;
            v_passed := passed_r; v_pass_ok := pass_ok_r;
            if pass_t_r < PASS_BANNER_FRAMES then
              v_pass_t := pass_t_r + 1;
            else
              v_pass_t := pass_t_r;
            end if;
            v_jingle := jingle_r; v_go := '0'; v_chirp := '0';

            btnc_rise := i_btnc = '1' and btnc_q = '0';
            btnu_rise := i_btnu = '1' and btnu_q = '0';
            moving := i_vel /= 0;
            ok_now := b(i_sw(15 downto 10) = "000000") & b(i_sw(9 downto 0) = POSTURE(9 downto 0));
            brake_on := i_b /= 0 or i_dump = '1' or ats_r = '1' or ovl_r = '1';
            -- R140: the track's limit; 45 in the brake zone
            if mode_r = M_APPROACH then
              ovr := i_vel >= to_unsigned(OVERSPEED_UV(2), 26);
              ats_hi := i_vel >= to_unsigned(ATS_UV(2), 26);
            elsif oncur_r = '1' then
              ovr := i_vel >= to_unsigned(OVERSPEED_UV(1), 26);
              ats_hi := i_vel >= to_unsigned(ATS_UV(1), 26);
            else
              ovr := i_vel >= to_unsigned(OVERSPEED_UV(0), 26);
              ats_hi := i_vel >= to_unsigned(ATS_UV(0), 26);
            end if;
            ovr45 := i_vel >= to_unsigned(OVERSPEED_UV(2), 26);

            case m is
              when M_CALIB =>
                v_chirp := (ok_now(1) and not ok_prev(1)) or (ok_now(0) and not ok_prev(0));
                if i_sw = POSTURE and btnc_rise then
                  v_mode := M_DEPART; v_leg := '0'; v_wipe := (others => '0');
                  v_stand := (others => '0');
                  v_acc := (others => '0'); v_late := '0'; v_clk := (others => '0');
                  v_pend := to_signed(PASS_TENTHS(0), PEND_BITS);      -- R152: to the pass
                  v_passed := '0'; v_pass_ok := '0';
                  v_pass_t := to_unsigned(PASS_BANNER_FRAMES, 7);
                  v_still := (others => '0'); v_arr := (others => '0'); v_arr_late := '0';
                  v_score := (others => '0');
                  v_ats := '0'; v_ovl := '0'; v_tier := 0; v_horn := (others => '0');
                  v_crash := '0'; v_tover := '0'; v_rank := (others => '0');
                  v_clean := '1';
                  v_jingle := J_DEPART; v_go := '1';
                end if;

              when M_DEPART =>
                if v_wipe + WIPE_STEP >= OPEN_WIPE then
                  v_wipe := to_unsigned(OPEN_WIPE, 10);
                else
                  v_wipe := v_wipe + WIPE_STEP;
                end if;
                if mtimer_r = DEPART_FRAMES - 1 then
                  v_mode := M_RUN;
                end if;

              when M_RUN | M_APPROACH =>
                trip := false;
                if m = M_RUN then
                  v_stand := (others => '0');
                  v_still := (others => '0');
                  if dist_r <= to_signed(BRAKE_ZONE_MM, DIST_BITS) then
                    v_mode := M_APPROACH;
                    trip := ovr45;                      -- entering the zone above 45
                  else
                    trip := ats_hi;
                  end if;
                else
                  trip := ats_hi;
                end if;
                -- ATS: release when no longer overspeed, else trip once
                if v_ats = '1' then
                  if not ovr then
                    v_ats := '0';
                  end if;
                elsif trip then
                  v_ats := '1';
                  if v_score >= PTS_ATS then
                    v_score := v_score - PTS_ATS;
                  else
                    v_score := (others => '0');
                  end if;
                  v_clean := '0';
                end if;
                -- the horn at the whistle signs
                if btnu_rise then
                  for k in 0 to WHISTLE'length - 1 loop
                    if i_pos >= to_unsigned(WHISTLE(k), 24)
                       and i_pos < to_unsigned(WHISTLE(k) + HORN_WINDOW_MM, 24)
                       and v_horn(k) = '0' then
                      v_horn(k) := '1';
                      v_score := v_score + PTS_HORN;
                    end if;
                  end loop;
                end if;
                -- R152: the timed pass, judged on the frame the front passes the platform's end
                if v_passed = '0' and i_pos >= to_unsigned(PASS_AT(idx(leg_r)), 24) then
                  v_passed := '1'; v_pass_t := (others => '0');
                  if v_clk <= to_unsigned(PASS_TOL_BCD, 16) then
                    v_pass_ok := '1';
                    v_score := v_score + PTS_PASS;
                  else
                    v_pass_ok := '0';
                  end if;
                  v_pend := v_pend + to_signed(LEG_TENTHS(idx(leg_r)) - PASS_TENTHS(idx(leg_r)), PEND_BITS);
                end if;
                -- a clean leg
                if ((i_gap and GAP_THR) /= x"0000" and i_p > p_prev)
                   or ((i_gap and GAP_BRK) /= x"0000" and i_b > b_prev) then
                  v_clean := '0';
                end if;
                if i_dump = '1' and moving then
                  v_clean := '0';
                end if;
                -- the arrival: each time the train comes to a stand, brake or not (R56);
                -- standing with a brake applied; standing at all
                if m = M_APPROACH then
                  if not moving and (mov_r = '1' or mtimer_r = 0) then
                    v_arr := clk_r;
                    v_arr_late := late_r;
                  end if;
                  if moving or not brake_on then
                    v_stand := (others => '0');
                  elsif stand_r /= 63 then
                    v_stand := stand_r + 1;
                  end if;
                  if moving then
                    v_still := (others => '0');
                  elsif still_r /= 1023 then
                    v_still := still_r + 1;
                  end if;
                end if;
                -- R145: past the platform's end, any station: the overrun latch
                if m = M_APPROACH and e_r >= to_signed(BUFFER_MM, DIST_BITS) and v_ovl = '0' then
                  v_ovl := '1'; v_clean := '0';
                end if;
                if v_mode = M_APPROACH
                   and (v_stand = STAND_FRAMES or v_still = STAND_MAX_FRAMES) then
                  t := tier_of(e_r);
                  good := t = T_PERFECT or t = T_GREAT or t = T_LATE;
                  v_score := v_score + TIER_PTS(t);
                  if good then
                    v_score := v_score + early_bonus(v_arr_late, v_arr);   -- R143
                  end if;
                  if good and v_clean = '1' then
                    v_score := v_score + PTS_SMOOTH;
                  end if;
                  v_pend := to_signed(TIER_TENTHS(t), PEND_BITS);
                  v_mode := M_SCORE; v_tier := t; v_ats := '0'; v_ovl := '0';
                  v_stand := (others => '0');
                  v_still := (others => '0');
                  if good then v_jingle := J_VICTORY; else v_jingle := J_FAIL; end if;
                  v_go := '1';
                elsif (v_mode = M_RUN or v_mode = M_APPROACH) and late_r = '1'
                      and clk_r >= LATE_MAX_B then
                  v_mode := M_RESULT; v_tover := '1';
                  v_rank := rank_of(v_score, '0', '1');
                  v_ats := '0'; v_ovl := '0';
                  v_jingle := J_FAIL; v_go := '1';
                end if;

              when M_SCORE =>
                if mtimer_r >= SCORE_HOLD - 1 and pend_r = 0 then
                  if leg_r = '1' then                       -- a finished course (R56)
                    v_mode := M_RESULT;
                    v_rank := rank_of(v_score, '0', '0');
                  elsif late_r = '1' and clk_r >= LATE_MAX_B then
                    v_mode := M_RESULT; v_tover := '1';
                    v_rank := rank_of(v_score, '0', '1');
                    v_jingle := J_FAIL; v_go := '1';
                  else
                    v_mode := M_DEPART; v_leg := '1';
                    if late_r = '0' then
                      v_clk := (others => '0');            -- an early train waits (R53)
                    end if;
                    v_pend := to_signed(PASS_TENTHS(1), PEND_BITS);    -- R152
                    v_passed := '0'; v_pass_ok := '0';
                    v_clean := '1';
                    v_jingle := J_DEPART; v_go := '1';
                  end if;
                end if;

              when M_RESULT =>
                if mtimer_r >= RESULT_HOLD - 1 and btnc_rise then
                  v_mode := M_CALIB; v_leg := '0'; v_wipe := (others => '0');
                end if;

              when others =>
                v_mode := M_CALIB;
            end case;

            mode_r <= v_mode; leg_r <= v_leg; wipe_r <= v_wipe; stand_r <= v_stand;
            still_r <= v_still; mov_r <= b(moving);
            acc_r <= v_acc; late_r <= v_late; clk_r <= v_clk; pend_r <= v_pend;
            arr_r <= v_arr; arr_late_r <= v_arr_late; score_r <= v_score;
            ats_r <= v_ats; ovl_r <= v_ovl; tier_r <= v_tier; clean_r <= v_clean;
            horn_r <= v_horn; crash_r <= v_crash; tover_r <= v_tover; rank_r <= v_rank;
            jingle_r <= v_jingle; go_r <= v_go; chirp_r <= v_chirp;
            passed_r <= v_passed; pass_ok_r <= v_pass_ok; pass_t_r <= v_pass_t;
            if (m = M_DEPART or m = M_RUN or m = M_APPROACH)
               and (i_gap and not gap_prev) /= x"0000" then
              blip_r <= '1';
            else
              blip_r <= '0';
            end if;
            if v_mode /= m then
              mtimer_r <= (others => '0');
            elsif mtimer_r /= 255 then
              mtimer_r <= mtimer_r + 1;
            end if;
            btnc_q <= i_btnc; btnu_q <= i_btnu; p_prev <= i_p; b_prev <= i_b;
            gap_prev <= i_gap; ok_prev <= ok_now;
            seq <= S_VIEW;

          when S_VIEW =>
            vd := stop_of(leg_r) - signed(resize(i_pos, DIST_BITS));
            ve := -vd;
            vdist_r <= vd;
            ve_r <= ve;
            if ve < 0 then
              a := unsigned(vd);
            else
              a := unsigned(ve);
            end if;
            vae_r <= a;
            if passed_r = '0' and (mode_r = M_DEPART or mode_r = M_RUN) then   -- R152: to the pass point
              vd := to_signed(PASS_AT(idx(leg_r)), DIST_BITS) - signed(resize(i_pos, DIST_BITS));
            end if;
            if mode_r = M_CALIB or vd <= 0 then
              dm_op <= (others => '0');
            else
              dm_op <= unsigned(vd(DM_BITS - 1 downto 0));
            end if;
            if a < DOCK_MM then
              cm_op <= resize(a, CMA_BITS);              -- R146: cm rounded down
            else
              cm_op <= to_unsigned(DOCK_MM, CMA_BITS);
            end if;
            seq <= S_MUL;

          when S_MUL =>
            prod_m <= dm_op * K1000;
            prod_c <= cm_op * K10;
            seq <= S_BCD;

          when S_BCD =>
            seq <= S_WAIT;

          when S_WAIT =>
            if sc_done = '1' then
              running := mode_r = M_RUN or mode_r = M_APPROACH;
              calib := mode_r = M_CALIB;
              judged := mode_r = M_APPROACH or mode_r = M_SCORE or mode_r = M_RESULT;   -- R141
              result := mode_r = M_RESULT;
              vyel := vdist_r <= to_signed(YELLOW_AT_MM, DIST_BITS);
              vcur := oncur_r = '1';
              if mode_r = M_APPROACH then
                vovr := running and i_vel >= to_unsigned(OVERSPEED_UV(2), 26);
              elsif vcur then
                vovr := running and i_vel >= to_unsigned(OVERSPEED_UV(1), 26);
              else
                vovr := running and i_vel >= to_unsigned(OVERSPEED_UV(0), 26);
              end if;
              dock := judged and vae_r <= DOCK_MM;
              ats_out := b(running and (ats_r = '1' or ovl_r = '1'));

              v := VIEW_ZERO;
              v.mode := mode_r;
              v.frame_ctr := i_fc;
              v.pos_mm := i_pos;
              v.leg := leg_r;
              v.speed_bcd := i_spd;
              if not calib then
                v.dist_bcd := dm_bcd;
              end if;
              if judged then
                if dock then
                  v.err_bcd := cm_bcd;
                else
                  v.err_bcd := x"999";
                end if;
                v.err_over := b(ve_r > 0);
              end if;
              v.dock := b(dock);
              v.sw := i_sw;
              if not calib then
                v.gap_mask := i_gap;
              end if;
              v.p_notch := i_p;
              v.b_notch := i_b;
              v.eb_armed := i_armed;
              v.eb_dump := i_dump;
              v.power_cut := i_pc and b(running);
              v.overspeed := b(vovr);
              v.ats := ats_out;
              if calib then
                v.aspect := A_GREEN;
              elsif mode_r = M_DEPART or mode_r = M_SCORE or mode_r = M_RESULT then
                v.aspect := A_RED;                       -- R142: standing
              elsif vyel then
                v.aspect := A_YELLOW;
              elsif cwarn_r = '1' then
                v.aspect := A_CURVE;
              else
                v.aspect := A_GREEN;
              end if;
              if not calib then
                if mode_r = M_APPROACH then
                  v.limit_bcd := LIM_YEL_B;
                elsif vcur then
                  v.limit_bcd := LIM_GREEN_B;
                else
                  v.limit_bcd := LIM_STR_B;
                end if;
                v.time_bcd := clk_r;
                v.time_late := late_r;
                v.score_bcd := sc_bcd;
                v.wipe := wipe_r;
              end if;
              if calib then
                if i_sw = POSTURE then
                  v.banner := BN_CONTROLLER_READY;
                else
                  v.banner := BN_NONE;
                end if;
              elsif mode_r = M_DEPART then
                v.banner := BN_READY_GO;
              elsif running then
                if ats_out = '1' then
                  v.banner := BN_ATS;
                elsif i_dump = '1' then
                  v.banner := BN_EMERGENCY;
                elsif pass_t_r < PASS_BANNER_FRAMES then           -- R152
                  if pass_ok_r = '1' then
                    v.banner := BN_PASS_OK;
                  else
                    v.banner := BN_PASS_MISS;
                  end if;
                elsif mode_r = M_APPROACH then
                  v.banner := BN_BRAKE_ZONE;
                elsif vyel then
                  v.banner := BN_STATION_AHEAD;          -- R139
                else
                  v.banner := BN_NONE;
                end if;
              elsif mode_r = M_SCORE then
                v.banner := tier_banner(tier_r);
              elsif tover_r = '1' then
                v.banner := BN_TIME_OVER;
              else
                v.banner := tier_banner(tier_r);
              end if;
              if result then
                v.rank := rank_r;
                if mtimer_r < FX_FRAMES then             -- the first 60 frames (R56)
                  v.fx_flash := crash_r;
                  v.fx_shake := crash_r;
                end if;
              end if;

              s.horn := i_btnu;
              s.emg_hiss := b(running and (i_dump = '1' or ats_out = '1') and i_vel /= 0);
              s.overspeed := b(vovr);
              s.power_cut := v.power_cut;
              s.gap_blip := blip_r;
              s.ok_chirp := chirp_r;
              s.jingle := jingle_r;
              s.jingle_go := go_r;

              vw_r <= v;
              snd_r <= s;
              run_r <= b(running);
              clr_r <= b(calib);
              ats_o <= ats_out;
              strobe_r <= b(mode_r = M_DEPART or running);
              done_r <= '1';
              seq <= S_IDLE;
            end if;

          when others =>
            seq <= S_IDLE;
        end case;
      end if;
    end if;
  end process;

  run_en    <= run_r;
  pos_clr   <= clr_r;
  ats_brake <= ats_o;
  strobe_en <= strobe_r;
  vw        <= vw_r;
  snd       <= snd_r;
  done      <= done_r;
end architecture;
