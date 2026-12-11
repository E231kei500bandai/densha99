-- gpu_hud: the Stage 5c HUD, the picture's last stage (design section 22; the
-- twin's hud2.compose after densha_render's part: the state step, the frame
-- side, the pixel stage).
--
-- Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: none.
--
-- Equals hud2.compose's face over the base it is given.
--
-- Boundary: the HUD's look-ahead beam (la_col, la_row: every column of every row,
-- in order), the frame's view (stable from row HUD_STEP_ROW to the frame's end:
-- densha_render's vw_cur), sight_en (the stop sight is the HUD's: the mode
-- rule is in the flags); base_in, the picture under the face, BASE_LAT = 5 cycles
-- after la_col shows its column; rgb out FACE_LAT = 23 cycles after la_col, black
-- outside the active picture.
--   at la_row = HUD_STEP_ROW, la_col = 0: the state steps once (hud2.step with the
--   frame's view), and a cycle later the frame side and the pixel stage start their
--   frame setups with it.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.gpu_hud_pkg.all;
use work.gpu_hud_const_pkg.all;

entity gpu_hud is
  generic (G_FLAT : boolean := false);
  port (
    clk      : in  std_logic;
    rst      : in  std_logic;
    vw       : in  view_t;
    sight_en : in  std_logic;
    la_col   : in  unsigned(10 downto 0);
    la_row   : in  unsigned(9 downto 0);
    base_in  : in  unsigned(11 downto 0);
    rgb      : out unsigned(11 downto 0);
    overrun  : out std_logic                     -- sticky: a line rasteriser overran (tests)
  );
end entity;

architecture rtl of gpu_hud is
  signal step, setup : std_logic := '0';
  signal st : hud_state_t;
  signal s_on, t_over : std_logic;
  signal s_col, t_col : unsigned(11 downto 0);
  signal t_code : unsigned(1 downto 0);
  signal seq_busy, busy_d, zstart : std_logic := '0';
  signal n_run : cnt4_t;
  signal zr_ra, z_ra : unsigned(5 downto 0);
  signal zr_rd : std_logic_vector(RROW_W - 1 downto 0);
  signal z_rd : std_logic_vector(CELL_W - 1 downto 0);
  signal z_ink, z_blk : std_logic_vector(0 to 1);
  signal z_fill0, z_fill1 : unsigned(11 downto 0);
  signal z_swap, ovr_l, ovr_z : std_logic;
begin
  step <= '1' when la_row = HUD_STEP_ROW and la_col = 0 else '0';
  setup <= step when rising_edge(clk);

  u_state : entity work.gpu_hud_state
    port map (clk => clk, rst => rst, step => step, vw => vw, st => st);

  u_lines : entity work.gpu_hud_lines generic map (G_FLAT => G_FLAT)
    port map (clk => clk, rst => rst, setup => setup, vw => vw, st => st, sight_en => sight_en,
              la_col => la_col, la_row => la_row, s_on => s_on, s_col => s_col, t_code => t_code,
              t_col => t_col, t_over => t_over, z_ra => z_ra, z_rd => z_rd, zr_ra => zr_ra, zr_rd => zr_rd,
              n_run => n_run, seq_busy => seq_busy, seq_clocks => open, sh_clocks => open,
              tx_clocks => open, overrun => ovr_l);

  -- the stamp's frame setup once the sequencer has written the frame's tables
  busy_d <= seq_busy when rising_edge(clk);
  zstart <= busy_d and not seq_busy;
  u_stamp : entity work.gpu_hud_stamp generic map (G_FLAT => G_FLAT)
    port map (clk => clk, rst => rst, start => zstart, n_z => n_run(3), zr_ra => zr_ra, zr_rd => zr_rd,
              z_ra => z_ra, z_rd => z_rd, la_col => la_col, la_row => la_row, z_ink => z_ink,
              z_blk => z_blk, z_fill0 => z_fill0, z_fill1 => z_fill1, z_swap => z_swap,
              zk_clocks => open, overrun => ovr_z);
  overrun <= ovr_l or ovr_z;

  u_face : entity work.gpu_hud_face generic map (G_FLAT => G_FLAT)
    port map (clk => clk, rst => rst, setup => setup, vw => vw, st => st, la_col => la_col,
              la_row => la_row, s_on => s_on, s_col => s_col, t_code => t_code, t_col => t_col,
              t_over => t_over, base_in => base_in, z_ink => z_ink, z_blk => z_blk, z_fill0 => z_fill0,
              z_fill1 => z_fill1, z_swap => z_swap, rgb => rgb, busy => open);
end architecture;
