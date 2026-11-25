-- train_physics: one integration step per frame (architecture §3, §6; rulings R47, R49).
--
-- Drafted with generative AI (Claude Opus, Stage 2 coder session) for the
-- CPE 487 final project. Starting point: none.
--
-- On `step` (ignored while a step is running) the inputs are latched and:
--   S_RATE  brake = EB_UV if eb_dump or ats_brake, else BRAKE_UV(b_notch)
--           trac  = POWER_UV(p_notch) if p_notch > 0, b_notch = 0, no eb/ats and
--                   vel < cut-out(p_notch) + DRAG_UV, else 0 (R49: under power vel
--                   never falls below the cut-out, so the km/h readout holds steady)
--           dec   = DRAG_UV + brake (drag every frame; the clamp absorbs it at rest)
--           power_cut = p_notch > 0 and (b_notch > 0 or eb_dump or ats_brake)
--   S_VEL   vel = max(0, vel + trac - dec); 0 on pos_clr or run_en = '0'
--   S_POS   pos_q = min(pos_q + vel, 2^40 - 1) with the new vel; 0 on pos_clr;
--           held while run_en = '0'
--   S_MUL   prod = vel * KMH_FROM_UV_K (26 x 14 = 40 bits, exact, registered)
--   S_BCD   bin2bcd on prod(39 downto 32), floor km/h (ruling R22)
--   S_WAIT  speed_bcd loaded, done pulses
-- Step to done is 15 cycles (budget 256, architecture §2); twin STEP_CYCLES.
-- No upper clamp: VEL_MAX, the highest reachable speed, is asserted below 2^26.
-- p_notch 7 and b_notch 9..15 cannot come from console_input (fail safe if they
-- did): p 7 applies no traction, but power_cut still follows p /= 0; b 9..15
-- brake at the B8 rate. Twin: tools/densha/physics.py step() (which rejects them).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_const_pkg.all;

entity train_physics is
  port (
    clk       : in  std_logic;
    rst       : in  std_logic;
    step      : in  std_logic;
    run_en    : in  std_logic;
    pos_clr   : in  std_logic;
    p_notch   : in  unsigned(2 downto 0);
    b_notch   : in  unsigned(3 downto 0);
    eb_dump   : in  std_logic;
    ats_brake : in  std_logic;
    vel       : out unsigned(25 downto 0);
    pos_mm    : out unsigned(23 downto 0);
    speed_bcd : out unsigned(11 downto 0);
    power_cut : out std_logic;
    done      : out std_logic
  );
end entity;

architecture rtl of train_physics is
  constant VEL_BITS  : natural := 26;
  constant POS_BITS  : natural := 40;
  constant RATE_BITS : natural := 16;
  constant DEC_BITS  : natural := 17;
  constant PROD_BITS : natural := 40;
  constant K_BITS    : natural := PROD_BITS - VEL_BITS;    -- 14
  constant KMH_BITS  : natural := 8;

  type rate_rom_t is array (natural range <>) of unsigned(RATE_BITS - 1 downto 0);
  type cut_rom_t  is array (0 to 7) of unsigned(VEL_BITS - 1 downto 0);

  function power_rom return rate_rom_t is
    variable r : rate_rom_t(0 to 7) := (others => (others => '0'));
  begin
    for i in 0 to 6 loop
      r(i) := to_unsigned(POWER_UV(i), RATE_BITS);
    end loop;
    return r;
  end function;

  function brake_rom return rate_rom_t is
    variable r : rate_rom_t(0 to 15);
  begin
    for i in 0 to 15 loop
      if i <= 8 then
        r(i) := to_unsigned(BRAKE_UV(i), RATE_BITS);
      else
        r(i) := to_unsigned(BRAKE_UV(8), RATE_BITS);
      end if;
    end loop;
    return r;
  end function;

  -- traction limit per notch: the cut-out plus DRAG_UV (R49); 0 for P0 and code 7
  function lim_rom return cut_rom_t is
    variable r : cut_rom_t := (others => (others => '0'));
  begin
    for i in 1 to 6 loop
      r(i) := to_unsigned(POWER_CUTOUT_KMH(i) * UV_PER_KMH + DRAG_UV, VEL_BITS);
    end loop;
    return r;
  end function;

  function vel_max_f return natural is
    variable m, v : natural := 0;
  begin
    for p in 1 to 6 loop
      v := POWER_CUTOUT_KMH(p) * UV_PER_KMH + DRAG_UV - 1 + POWER_UV(p) - DRAG_UV;
      if v > m then
        m := v;
      end if;
    end loop;
    return m;
  end function;

  constant POWER_TBL : rate_rom_t(0 to 7)  := power_rom;
  constant BRAKE_TBL : rate_rom_t(0 to 15) := brake_rom;
  constant LIM_TBL   : cut_rom_t := lim_rom;
  constant VEL_MAX   : natural := vel_max_f;
  constant DRAG_U    : unsigned(DEC_BITS - 1 downto 0) := to_unsigned(DRAG_UV, DEC_BITS);
  constant EB_U      : unsigned(DEC_BITS - 1 downto 0) := to_unsigned(EB_UV, DEC_BITS);
  constant KMH_K_U   : unsigned(K_BITS - 1 downto 0) := to_unsigned(KMH_FROM_UV_K, K_BITS);

  type state_t is (S_IDLE, S_RATE, S_VEL, S_POS, S_MUL, S_BCD, S_WAIT);
  signal st : state_t := S_IDLE;

  signal p_r    : unsigned(2 downto 0) := (others => '0');
  signal b_r    : unsigned(3 downto 0) := (others => '0');
  signal emg_r  : std_logic := '0';
  signal run_r  : std_logic := '0';
  signal clr_r  : std_logic := '0';
  signal trac_r : unsigned(RATE_BITS - 1 downto 0) := (others => '0');
  signal dec_r  : unsigned(DEC_BITS - 1 downto 0) := (others => '0');
  signal vel_r  : unsigned(VEL_BITS - 1 downto 0) := (others => '0');
  signal pos_q  : unsigned(POS_BITS - 1 downto 0) := (others => '0');
  signal mul_a  : unsigned(VEL_BITS - 1 downto 0) := (others => '0');
  signal prod   : unsigned(PROD_BITS - 1 downto 0) := (others => '0');
  signal pc_r   : std_logic := '0';
  signal spd_r  : unsigned(11 downto 0) := (others => '0');
  signal done_r : std_logic := '0';

  signal bcd_start : std_logic;
  signal bcd_out   : unsigned(11 downto 0);
  signal bcd_done  : std_logic;
begin
  -- elaboration checks
  assert VEL_MAX < 2 ** VEL_BITS report "VEL_MAX does not fit vel" severity failure;
  assert KMH_FROM_UV_K < 2 ** K_BITS report "KMH_FROM_UV_K wider than 14 bits" severity failure;
  assert PROD_BITS - KMH_FROM_UV_S = KMH_BITS report "km/h slice is not 8 bits" severity failure;
  assert DRAG_UV + EB_UV < 2 ** DEC_BITS report "dec does not fit 17 bits" severity failure;
  assert POWER_UV'length = 7 and BRAKE_UV'length = 9 and POWER_CUTOUT_KMH'length = 7
    report "notch table shape" severity failure;

  bcd_start <= '1' when st = S_BCD else '0';

  u_bcd : entity work.bin2bcd
    generic map (BIN_BITS => KMH_BITS, DIGITS => 3)
    port map (clk => clk, rst => rst, start => bcd_start,
              bin => prod(PROD_BITS - 1 downto KMH_FROM_UV_S), bcd => bcd_out, done => bcd_done);

  process (clk)
    variable acc  : unsigned(VEL_BITS downto 0);           -- 27 bits
    variable diff : signed(VEL_BITS + 1 downto 0);         -- 28 bits
    variable sum  : unsigned(POS_BITS downto 0);           -- 41 bits
  begin
    if rising_edge(clk) then
      done_r <= '0';
      if rst = '1' then
        st     <= S_IDLE;
        p_r    <= (others => '0');
        b_r    <= (others => '0');
        emg_r  <= '0';
        run_r  <= '0';
        clr_r  <= '0';
        trac_r <= (others => '0');
        dec_r  <= (others => '0');
        vel_r  <= (others => '0');
        pos_q  <= (others => '0');
        mul_a  <= (others => '0');
        prod   <= (others => '0');
        pc_r   <= '0';
        spd_r  <= (others => '0');
      else
        case st is
          when S_IDLE =>
            if step = '1' then
              p_r   <= p_notch;
              b_r   <= b_notch;
              emg_r <= eb_dump or ats_brake;
              run_r <= run_en;
              clr_r <= pos_clr;
              st    <= S_RATE;
            end if;

          when S_RATE =>
            if emg_r = '1' then
              dec_r <= DRAG_U + EB_U;
            else
              dec_r <= DRAG_U + resize(BRAKE_TBL(to_integer(b_r)), DEC_BITS);
            end if;
            if p_r /= 0 and b_r = 0 and emg_r = '0' and vel_r < LIM_TBL(to_integer(p_r)) then
              trac_r <= POWER_TBL(to_integer(p_r));
            else
              trac_r <= (others => '0');
            end if;
            if p_r /= 0 and (b_r /= 0 or emg_r = '1') then
              pc_r <= '1';
            else
              pc_r <= '0';
            end if;
            st <= S_VEL;

          when S_VEL =>
            acc  := resize(vel_r, VEL_BITS + 1) + resize(trac_r, VEL_BITS + 1);
            diff := signed('0' & acc) - signed(resize(dec_r, VEL_BITS + 2));
            if clr_r = '1' or run_r = '0' or diff < 0 then
              vel_r <= (others => '0');
            else
              vel_r <= unsigned(diff(VEL_BITS - 1 downto 0));
            end if;
            st <= S_POS;

          when S_POS =>
            sum := resize(pos_q, POS_BITS + 1) + resize(vel_r, POS_BITS + 1);
            if clr_r = '1' then
              pos_q <= (others => '0');
            elsif run_r = '1' then
              if sum(POS_BITS) = '1' then
                pos_q <= (others => '1');
              else
                pos_q <= sum(POS_BITS - 1 downto 0);
              end if;
            end if;
            mul_a <= vel_r;
            st    <= S_MUL;

          when S_MUL =>
            prod <= mul_a * KMH_K_U;
            st   <= S_BCD;

          when S_BCD =>
            st <= S_WAIT;

          when S_WAIT =>
            if bcd_done = '1' then
              spd_r  <= bcd_out;
              done_r <= '1';
              st     <= S_IDLE;
            end if;

          when others =>
            st <= S_IDLE;
        end case;
      end if;
    end if;
  end process;

  vel       <= vel_r;
  pos_mm    <= pos_q(POS_BITS - 1 downto 16);
  speed_bcd <= spd_r;
  power_cut <= pc_r;
  done      <= done_r;
end architecture;
