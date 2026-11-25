-- densha_top: the Nexys A7-100T board around the Densha 99 game (architecture §1,
-- §2, §6; rulings R6, R61, R63).
--
-- Drafted with generative AI (Claude Opus, Stage 5 coder session). Starting point:
-- none for the file (the course Lab 3 vga_top, /home/opc/ene/work/cpe-487/lab-3/
-- materials/vga_top.vhd, shows the same pattern of a clock-wizard component feeding
-- the VGA blocks, which is all that was taken from it). No logic of its own:
--   * clock: the course clk_wiz_0 wrapper (src/xilinx/), 100 MHz -> exactly 40 MHz;
--   * reset (architecture §1 rule 2, ruling R63): CPU_RESETN and locked through two
--     flip-flops on clk_pix (initial '0', ASYNC_REG), rst = not the second. Reset is
--     held from configuration until two clean edges after lock and button release;
--     the first cycle with rst = '0' is vga_timing's frame_tick;
--   * wiring of every block, the frame chain
--       frame_tick -> console_input -> train_physics -> game_fsm -> renderer setup
--     and frame_tick straight to gpu_video, where it starts the 3D engine's job
--     (Stage 5b, ruling R73; the 3D picture is one frame behind the HUD)
--     each stage started by the previous one's done pulse; run_en, pos_clr,
--     ats_brake and strobe_en flow back and take effect on the next frame;
--   * AUD_PWM is open drain: '0' or released ('Z'), never driven high (manual §15);
--     AUD_SD tied to '1'.
-- Every block is a component, not `entity work.x`, so that this file analyses on its
-- own in the src/ lint's sorted order and the simulation binds the clock stand-in
-- tests/vhdl/sim_clk_wiz_0.vhd by name. Pins: constraints/densha_top.xdc.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;

entity densha_top is
  generic (
    -- the 3D picture (true) or the flat fallback of ruling R37 (false):
    -- vivado ... -source scripts/build.tcl -tclargs flat builds the fallback
    G_3D   : boolean := true;
    -- simulation only: the engine's memories as one array each (fast in nvc);
    -- ships false, which scripts/build.tcl checks (ruling R73)
    G_FLAT : boolean := false
  );
  port (
    CLK100MHZ  : in  std_logic;
    CPU_RESETN : in  std_logic;
    SW         : in  std_logic_vector(15 downto 0);
    BTNC       : in  std_logic;
    BTNU       : in  std_logic;
    LED        : out std_logic_vector(15 downto 0);
    LED16_R    : out std_logic;
    LED17_R    : out std_logic;
    VGA_R      : out std_logic_vector(3 downto 0);
    VGA_G      : out std_logic_vector(3 downto 0);
    VGA_B      : out std_logic_vector(3 downto 0);
    VGA_HS     : out std_logic;
    VGA_VS     : out std_logic;
    CA         : out std_logic;
    CB         : out std_logic;
    CC         : out std_logic;
    CD         : out std_logic;
    CE         : out std_logic;
    CF         : out std_logic;
    CG         : out std_logic;
    DP         : out std_logic;
    AN         : out std_logic_vector(7 downto 0);
    AUD_PWM    : out std_logic;
    AUD_SD     : out std_logic
  );
end entity;

architecture rtl of densha_top is

  component clk_wiz_0
    port (
      clk_in1  : in  std_logic;
      clk_out1 : out std_logic;
      locked   : out std_logic
    );
  end component;

  component vga_timing
    generic (
      H_ACTIVE, H_FP, H_SYNC, H_TOTAL, V_ACTIVE, V_FP, V_SYNC, V_TOTAL : positive;
      SYNC_ACTIVE : natural
    );
    port (
      clk, rst   : in  std_logic;
      col        : out unsigned(10 downto 0);
      row        : out unsigned(9 downto 0);
      active     : out std_logic;
      hsync      : out std_logic;
      vsync      : out std_logic;
      line_tick  : out std_logic;
      frame_tick : out std_logic;
      frame_ctr  : out unsigned(7 downto 0)
    );
  end component;

  component console_input
    port (
      clk, rst   : in  std_logic;
      sw_raw     : in  std_logic_vector(15 downto 0);
      btnc_raw   : in  std_logic;
      btnu_raw   : in  std_logic;
      frame_tick : in  std_logic;
      strobe_en  : in  std_logic;
      blink      : in  std_logic;
      sw         : out std_logic_vector(15 downto 0);
      btnc       : out std_logic;
      btnu       : out std_logic;
      p_notch    : out unsigned(2 downto 0);
      b_notch    : out unsigned(3 downto 0);
      eb_armed   : out std_logic;
      eb_dump    : out std_logic;
      gap_mask   : out std_logic_vector(15 downto 0);
      led        : out std_logic_vector(15 downto 0);
      led_rgb_r  : out std_logic_vector(1 downto 0);
      done       : out std_logic
    );
  end component;

  component train_physics
    port (
      clk, rst  : in  std_logic;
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
  end component;

  component game_fsm
    port (
      clk, rst   : in  std_logic;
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
  end component;

  component gpu_video
    generic (
      G_3D   : boolean := true;
      G_FLAT : boolean := false
    );
    port (
      clk        : in  std_logic;
      rst        : in  std_logic;
      col        : in  unsigned(10 downto 0);
      row        : in  unsigned(9 downto 0);
      active     : in  std_logic;
      hsync_in   : in  std_logic;
      vsync_in   : in  std_logic;
      line_tick  : in  std_logic;
      frame_tick : in  std_logic;
      setup      : in  std_logic;
      vw         : in  view_t;
      rgb        : out unsigned(11 downto 0);
      hsync      : out std_logic;
      vsync      : out std_logic
    );
  end component;

  component seven_seg_mux
    port (
      clk, rst : in  std_logic;
      vw       : in  view_t;
      seg      : out std_logic_vector(6 downto 0);
      dp       : out std_logic;
      an       : out std_logic_vector(7 downto 0)
    );
  end component;

  component audio_pwm
    port (
      clk, rst : in  std_logic;
      snd      : in  snd_t;
      aud_bit  : out std_logic
    );
  end component;

  -- clock and reset
  signal clk_pix, locked, rst : std_logic;
  signal rst_s1, rst_s2 : std_logic := '0';      -- '0' from configuration: reset held
  attribute ASYNC_REG : string;
  attribute ASYNC_REG of rst_s1 : signal is "TRUE";
  attribute ASYNC_REG of rst_s2 : signal is "TRUE";

  -- video timing
  signal col : unsigned(10 downto 0);
  signal row : unsigned(9 downto 0);
  signal active, hsync_raw, vsync_raw, line_tick, frame_tick : std_logic;
  signal frame_ctr : unsigned(7 downto 0);

  -- console (c_ names: VHDL is case-blind, SW/BTNC/BTNU are the pins)
  signal c_sw, gap_mask : std_logic_vector(15 downto 0);
  signal c_btnc, c_btnu, eb_armed, eb_dump, con_done : std_logic;
  signal p_notch : unsigned(2 downto 0);
  signal b_notch : unsigned(3 downto 0);
  signal led_rgb_r : std_logic_vector(1 downto 0);

  -- physics
  signal vel : unsigned(25 downto 0);
  signal pos_mm : unsigned(23 downto 0);
  signal speed_bcd : unsigned(11 downto 0);
  signal power_cut, phys_done : std_logic;

  -- game
  signal run_en, pos_clr, ats_brake, strobe_en, game_done : std_logic;
  signal vw : view_t;
  signal snd : snd_t;

  -- outputs
  signal rgb : unsigned(11 downto 0);
  signal seg : std_logic_vector(6 downto 0);
  signal aud_bit : std_logic;

begin

  -- ------------------------------------------------------------ clock and reset
  u_clk : clk_wiz_0
    port map (clk_in1 => CLK100MHZ, clk_out1 => clk_pix, locked => locked);

  process (clk_pix)
  begin
    if rising_edge(clk_pix) then
      rst_s1 <= CPU_RESETN and locked;
      rst_s2 <= rst_s1;
    end if;
  end process;

  rst <= not rst_s2;

  -- ------------------------------------------------------------ the frame chain
  u_vga : vga_timing
    generic map (H_ACTIVE => H_ACTIVE, H_FP => H_FP, H_SYNC => H_SYNC, H_TOTAL => H_TOTAL,
                 V_ACTIVE => V_ACTIVE, V_FP => V_FP, V_SYNC => V_SYNC, V_TOTAL => V_TOTAL,
                 SYNC_ACTIVE => SYNC_ACTIVE)
    port map (clk => clk_pix, rst => rst, col => col, row => row, active => active,
              hsync => hsync_raw, vsync => vsync_raw, line_tick => line_tick,
              frame_tick => frame_tick, frame_ctr => frame_ctr);

  u_con : console_input
    port map (clk => clk_pix, rst => rst, sw_raw => SW, btnc_raw => BTNC, btnu_raw => BTNU,
              frame_tick => frame_tick, strobe_en => strobe_en, blink => frame_ctr(2),
              sw => c_sw, btnc => c_btnc, btnu => c_btnu, p_notch => p_notch, b_notch => b_notch,
              eb_armed => eb_armed, eb_dump => eb_dump, gap_mask => gap_mask, led => LED,
              led_rgb_r => led_rgb_r, done => con_done);

  u_phys : train_physics
    port map (clk => clk_pix, rst => rst, step => con_done, run_en => run_en,
              pos_clr => pos_clr, p_notch => p_notch, b_notch => b_notch, eb_dump => eb_dump,
              ats_brake => ats_brake, vel => vel, pos_mm => pos_mm, speed_bcd => speed_bcd,
              power_cut => power_cut, done => phys_done);

  u_game : game_fsm
    port map (clk => clk_pix, rst => rst, step => phys_done, sw => c_sw, btnc => c_btnc,
              btnu => c_btnu, p_notch => p_notch, b_notch => b_notch, eb_armed => eb_armed,
              eb_dump => eb_dump, gap_mask => gap_mask, vel => vel, pos_mm => pos_mm,
              speed_bcd => speed_bcd, power_cut => power_cut, frame_ctr => frame_ctr,
              run_en => run_en, pos_clr => pos_clr, ats_brake => ats_brake,
              strobe_en => strobe_en, vw => vw, snd => snd, done => game_done);

  -- ------------------------------------------------------------ the picture
  -- gpu_video (architecture §7b, "The engine in VHDL"; ruling R73): densha_render's
  -- ports plus frame_tick, which starts each engine job and swaps the buffers when the
  -- last job has finished. G_3D false is densha_render alone (the fallback). The
  -- label stays u_render so the build summary's hierarchy filters still hold.
  u_render : gpu_video
    generic map (G_3D => G_3D, G_FLAT => G_FLAT)
    port map (clk => clk_pix, rst => rst, col => col, row => row, active => active,
              hsync_in => hsync_raw, vsync_in => vsync_raw, line_tick => line_tick,
              frame_tick => frame_tick, setup => game_done, vw => vw, rgb => rgb,
              hsync => VGA_HS, vsync => VGA_VS);

  VGA_R <= std_logic_vector(rgb(11 downto 8));
  VGA_G <= std_logic_vector(rgb(7 downto 4));
  VGA_B <= std_logic_vector(rgb(3 downto 0));

  -- ------------------------------------------------------------ display and sound
  u_seg : seven_seg_mux
    port map (clk => clk_pix, rst => rst, vw => vw, seg => seg, dp => DP, an => AN);

  CA <= seg(6);
  CB <= seg(5);
  CC <= seg(4);
  CD <= seg(3);
  CE <= seg(2);
  CF <= seg(1);
  CG <= seg(0);

  LED16_R <= led_rgb_r(0);     -- architecture §6: led_rgb_r is (LD17, LD16)
  LED17_R <= led_rgb_r(1);

  u_aud : audio_pwm
    port map (clk => clk_pix, rst => rst, snd => snd, aud_bit => aud_bit);

  AUD_PWM <= '0' when aud_bit = '0' else 'Z';
  AUD_SD  <= '1';

end architecture;
