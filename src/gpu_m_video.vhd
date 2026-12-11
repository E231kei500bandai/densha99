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
-- buffer through scan-out (the sky panned by the front picture's heading) under the
-- Stage 5c HUD (gpu_hud, the picture's last stage; scanout.compose = hud2.compose
-- from the switch-over, ruling R136), whose state steps once a frame.
-- Boundary: densha_render's ports, unchanged, plus frame_tick (vga_timing's, the
-- first cycle of vertical blanking); rgb, hsync and vsync RENDER_LATENCY +
-- HUD_FACE_LAT - HUD_BASE_LAT after col.
--
-- Scan-out works on a look-ahead beam K = SCAN_LAT - 1 columns ahead of col (row
-- wrapped), registered, so that its pixel reaches densha_render's S3 in the cycle
-- its own S1/S2 values for that column do. densha_render (G_HUD2) gives the base:
-- the strip's sky, the view, the doors.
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
use work.gpu_hud_pkg.all;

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
  constant VID_LAT : natural := SCAN_LAT;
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
    signal sr_data, scene_c : c12_t;
    signal heading : yaw_t;
    signal fs_d : std_logic_vector(1 to 2) := (others => '0');
    signal counts : ecnts_t;
    type cpipe_t is array (SCAN_LAT to VID_LAT) of c12_t;
    signal sc_p : cpipe_t;
  begin
    assert K + H_ACTIVE < H_TOTAL report "gpu_video: look-ahead past the blanking" severity failure;

    -- Stage 5c: densha_render (its G_HUD2) gives the base (the strip's sky, the view, the
    -- doors) RENDER_LATENCY after col; gpu_hud takes it BASE_LAT after its own beam,
    -- which therefore runs BASE_LAT - RENDER_LATENCY columns ahead of col, and draws
    -- the face over it; the syncs are delayed by the face's remaining stages.
    b_hud : block
      constant AHEAD : natural := HUD_BASE_LAT - RENDER_LATENCY;
      constant TAIL : natural := HUD_FACE_LAT - HUD_BASE_LAT;
      function sync_off return std_logic is
      begin
        if SYNC_ACTIVE = 1 then return '0'; end if;
        return '1';
      end function;
      constant SYNC_OFF_LVL : std_logic := sync_off;
      signal base_c : c12_t;
      signal hs_r, vs_r : std_logic;
      signal hs_p, vs_p : std_logic_vector(1 to TAIL) := (others => SYNC_OFF_LVL);
      signal h_col : unsigned(10 downto 0) := (others => '0');
      signal h_row : unsigned(9 downto 0) := (others => '0');
    begin
      assert HUD_BASE_LAT >= RENDER_LATENCY report "gpu_video: the HUD's beam would trail col" severity failure;
      u_r : entity work.densha_render
        generic map (G_3D => true, G_SKIP_LINE => skip_line, G_HUD2 => true)
        port map (clk => clk, rst => rst, col => col, row => row, active => active,
                  hsync_in => hsync_in, vsync_in => vsync_in, line_tick => line_tick,
                  setup => setup, vw => vw, rgb => base_c, hsync => hs_r, vsync => vs_r,
                  ext_scene => sc_p(VID_LAT), ext_face => (others => '0'),
                  ext_face_on => '0', vw_cur => vw_cur);

      u_hud : entity work.gpu_hud generic map (G_FLAT => G_FLAT)
        port map (clk => clk, rst => rst, vw => vw_cur, sight_en => '1', la_col => h_col,
                  la_row => h_row, base_in => base_c, rgb => rgb, overrun => open);

      process (clk)
        variable c : natural range 0 to 4095;
      begin
        if rising_edge(clk) then
          -- registered: h_col = col + AHEAD in the cycle it is used
          c := to_integer(col) + AHEAD + 1;
          if c >= H_TOTAL then
            h_col <= to_unsigned(c - H_TOTAL, 11);
            if row = V_TOTAL - 1 then h_row <= (others => '0'); else h_row <= row + 1; end if;
          else
            h_col <= to_unsigned(c, 11);
            h_row <= row;
          end if;
          hs_p <= hs_r & hs_p(1 to TAIL - 1);
          vs_p <= vs_r & vs_p(1 to TAIL - 1);
          if rst = '1' then
            hs_p <= (others => SYNC_OFF_LVL);
            vs_p <= (others => SYNC_OFF_LVL);
          end if;
        end if;
      end process;
      hsync <= hs_p(TAIL);
      vsync <= vs_p(TAIL);

      -- the HUD is set up at HUD_STEP_ROW from vw_cur: the view must not change from
      -- then to the end of the frame's rows (densha_render latches it before row 612)
      -- pragma translate_off
      process (clk)
        variable prev : view_t := VIEW_ZERO;
      begin
        if rising_edge(clk) then
          assert rst = '1' or vw_cur = prev or (h_row >= V_ACTIVE and h_row < HUD_STEP_ROW)
            report "gpu_video: the view changed after the HUD's frame setup" severity failure;
          prev := vw_cur;
        end if;
      end process;
      -- pragma translate_on
    end block;

    u_core : entity work.gpu_core
      generic map (G_FLAT => G_FLAT, G_LIMIT => G_LIMIT, G_STALL => G_STALL)
      port map (clk => clk, rst => rst, tick => frame_tick, pos => vw_cur.pos_mm,
                dither => to_unsigned(DITHER_BAYER4, 2), sr_en => sr_en, sr_addr => sr_addr,
                sr_data => sr_data, front_valid => front_valid, swap_out => swap,
                heading => heading, counts => counts);

    -- the stop sight is gpu_hud's own shapes: scan-out's stays off
    u_scan : entity work.gpu_scanout generic map (G_FLAT => G_FLAT)
      port map (clk => clk, rst => rst, fs_start => fs_d(2), heading => heading,
                sight_on => '0', front_valid => front_valid, la_col => la_col,
                la_row => la_row, sr_en => sr_en, sr_addr => sr_addr, sr_data => sr_data,
                ext_scene => scene_c);

    -- each layer's pixel delayed to VID_LAT (index d holds it d cycles after la_col)
    sc_p(SCAN_LAT) <= scene_c;
    -- one register per stage, each its own statement (one driver per element)
    gen_sd : for d in SCAN_LAT + 1 to VID_LAT generate
      sc_p(d) <= sc_p(d - 1) when rising_edge(clk);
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
