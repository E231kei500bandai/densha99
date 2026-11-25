-- gpu_video: the 3D build's picture: densha_render's ports plus frame_tick
-- (architecture §7b, rulings R37, R54, R59; the twin's engine.run_frames and
-- scanout.compose).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point:
-- none.
--
-- Equals run_frames: each frame_tick swaps the buffers if the engine has finished
-- the back one and starts the next job, whose pos_mm is the view densha_render set
-- the frame up from (vw_cur, latched near the clear's end); the frame shows the front
-- buffer through scan-out (the sky panned by the front picture's heading, the sight
-- when the current view's mode has it) and the current view's HUD, text and face.
-- Boundary: densha_render's ports, unchanged, plus frame_tick (vga_timing's, the
-- first cycle of vertical blanking); rgb, hsync and vsync with densha_render's
-- RENDER_LATENCY.
--
-- The scanline layers work on a look-ahead beam K = VID_LAT - 1 columns ahead of
-- col (row wrapped), registered, so that their pixel reaches densha_render's S3 in
-- the cycle its own S1/S2 values for that column do; VID_LAT is the deeper of
-- scan-out's and the face's latencies, the shallower one delayed to it.
--
-- G_3D false: densha_render alone with its defaults (the flat picture, the fallback
-- of ruling R37); no engine, buffer or layer is built.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_video is
  generic (
    G_3D    : boolean := true;
    G_FLAT  : boolean := false;                -- memories in their one-array simulation form
    G_LIMIT : natural := G_MAX_SETUP_TRIS;     -- test only
    G_STALL : natural := 0                     -- test only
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
end entity;

architecture rtl of gpu_video is
  function maxn(a, b : natural) return natural is
  begin
    if a > b then return a; end if;
    return b;
  end function;
  constant VID_LAT : natural := maxn(SCAN_LAT, FACE_LAT);
  constant K : natural := VID_LAT - 1;
  constant DITHER_BAYER4 : natural := 0;       -- consts.DITHERS.index("bayer4"), LOOK_DEFAULT

  -- the text line the HUD face replaces (hud.screen_without_face): the 4x line at
  -- NUM_Y0 - 2 of either screen; exactly one
  function skip_line return integer is
    variable found : integer := -1;
  begin
    for i in SCREEN_DRIVE_FIRST to SCREEN_CALIB_FIRST + SCREEN_CALIB_COUNT - 1 loop
      if TLINE_Y0(i) = G_HUD_NUM_Y0 - 2 and TLINE_SCALE(i) = 2 then
        assert found < 0 report "gpu_video: two 4x numeral lines" severity failure;
        found := i;
      end if;
    end loop;
    assert found >= 0 report "gpu_video: no 4x numeral line" severity failure;
    return found;
  end function;
begin
  gen_flat : if not G_3D generate
    u_r : entity work.densha_render
      port map (clk => clk, rst => rst, col => col, row => row, active => active,
                hsync_in => hsync_in, vsync_in => vsync_in, line_tick => line_tick,
                setup => setup, vw => vw, rgb => rgb, hsync => hsync, vsync => vsync,
                vw_cur => open);
  end generate;

  gen_3d : if G_3D generate
    signal vw_cur : view_t;
    signal la_col : unsigned(10 downto 0) := (others => '0');
    signal la_row : unsigned(9 downto 0) := (others => '0');
    signal sr_en, front_valid, swap : std_logic;
    signal sr_addr : faddr_t;
    signal sr_data, scene_c, face_c : c12_t;
    signal heading : yaw_t;
    signal face_on, sight_on : std_logic;
    signal fs_d : std_logic_vector(1 to 2) := (others => '0');
    signal counts : ecnts_t;
    type cpipe_t is array (SCAN_LAT to VID_LAT) of c12_t;
    type fpipe_t is array (FACE_LAT to VID_LAT) of c12_t;
    signal sc_p : cpipe_t;
    signal fc_p : fpipe_t;
    signal fo_p : std_logic_vector(FACE_LAT to VID_LAT);
  begin
    assert K + H_ACTIVE < H_TOTAL report "gpu_video: look-ahead past the blanking" severity failure;

    u_r : entity work.densha_render
      generic map (G_3D => true, G_SKIP_LINE => skip_line)
      port map (clk => clk, rst => rst, col => col, row => row, active => active,
                hsync_in => hsync_in, vsync_in => vsync_in, line_tick => line_tick,
                setup => setup, vw => vw, rgb => rgb, hsync => hsync, vsync => vsync,
                ext_scene => sc_p(VID_LAT), ext_face => fc_p(VID_LAT),
                ext_face_on => fo_p(VID_LAT), vw_cur => vw_cur);

    u_core : entity work.gpu_core
      generic map (G_FLAT => G_FLAT, G_LIMIT => G_LIMIT, G_STALL => G_STALL)
      port map (clk => clk, rst => rst, tick => frame_tick, pos => vw_cur.pos_mm,
                dither => to_unsigned(DITHER_BAYER4, 2), sr_en => sr_en, sr_addr => sr_addr,
                sr_data => sr_data, front_valid => front_valid, swap_out => swap,
                heading => heading, counts => counts);

    sight_on <= '1' when vw_cur.mode = M_APPROACH or vw_cur.mode = M_SCORE else '0';

    u_scan : entity work.gpu_scanout generic map (G_FLAT => G_FLAT)
      port map (clk => clk, rst => rst, fs_start => fs_d(2), heading => heading,
                sight_on => sight_on, front_valid => front_valid, la_col => la_col,
                la_row => la_row, sr_en => sr_en, sr_addr => sr_addr, sr_data => sr_data,
                ext_scene => scene_c);

    u_face : entity work.gpu_face generic map (G_FLAT => G_FLAT)
      port map (clk => clk, vw => vw_cur, la_col => la_col, la_row => la_row,
                face => face_c, face_on => face_on);

    -- each layer's pixel delayed to VID_LAT (index d holds it d cycles after la_col)
    sc_p(SCAN_LAT) <= scene_c;
    fc_p(FACE_LAT) <= face_c;
    fo_p(FACE_LAT) <= face_on;
    -- one register per stage, each its own statement (one driver per element)
    gen_sd : for d in SCAN_LAT + 1 to VID_LAT generate
      sc_p(d) <= sc_p(d - 1) when rising_edge(clk);
    end generate;
    gen_fd : for d in FACE_LAT + 1 to VID_LAT generate
      fc_p(d) <= fc_p(d - 1) when rising_edge(clk);
      fo_p(d) <= fo_p(d - 1) when rising_edge(clk);
    end generate;

    process (clk)
      variable c : natural range 0 to 4095;
    begin
      if rising_edge(clk) then
        -- the look-ahead beam
        c := to_integer(col) + K;
        if c >= H_TOTAL then
          la_col <= to_unsigned(c - H_TOTAL, 11);
          if row = V_TOTAL - 1 then la_row <= (others => '0'); else la_row <= row + 1; end if;
        else
          la_col <= to_unsigned(c, 11);
          la_row <= row;
        end if;
        -- the sky's frame setup two cycles after the tick: the heading of the new
        -- front picture is in gpu_core's register by then
        fs_d <= frame_tick & fs_d(1);
      end if;
    end process;
  end generate;
end architecture;
