-- tb_gpu_video: drive gpu_video from vga_timing with views read from files and dump
-- the frames as .rgb12 (Stage 1b M5). Drafted with generative AI (Claude Opus, Stage
-- 1b coder session); starting point: tests/vhdl/tb_render_frame.vhd (its capture
-- process, unchanged in method).
--
-- Pixels are located from the OUTPUT sync, not from any latency constant: after the
-- end of a vsync pulse the line count steps at each end of an hsync pulse; active row
-- r is line V_BP + r and column c is H_BP + c cycles after that hsync end. Every
-- cycle outside the active area must show rgb = 0; no active pixel may hold a
-- metavalue.
--
-- Scenarios (generic SCENARIO):
--   normal    setup(A) SETUP_DELAY cycles after every frame_tick
--   sequence  setup(VIEW_A & k) SETUP_DELAY cycles after frame_tick k
--   late      setup(A) after tick 0 as normal; after tick 1 setup(B) seen at
--             (PULSE_ROW, 0), outside the start window (so held to the next
--             vblank); no pulse after later ticks
--   reset     as normal, and gpu_video alone (not vga_timing) reset for 3 cycles
--             at (300, 100) of frame RESET_FRAME; setup(B) after the ticks that
--             follow it when VIEW_B is given (two views: a mixed buffer would show)
-- STALL is gpu_video's test-only G_STALL (a job that overruns its frame); FLAT its
-- G_FLAT (false: every memory in its block form).
-- Frames 0 .. FRAMES-1 after reset are dumped to DUMP_PREFIX<n>.rgb12. Ends with
-- "TB_GPU_VIDEO PASS frames=<n>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.tb_util_pkg.all;

entity tb_gpu_video is
  generic (
    VIEW_A      : string;
    DUMP_PREFIX : string;
    SCENARIO    : string := "normal";
    FRAMES      : positive := 2;
    SETUP_DELAY : natural := 4353;
    G3D         : boolean := true;
    FLAT        : boolean := true;
    STALL       : natural := 0;
    VIEW_B      : string := "";
    PULSE_ROW   : natural := 620;
    RESET_FRAME : natural := 1
  );
end entity;

architecture sim of tb_gpu_video is
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal rrst, dut_rst : std_logic := '0';
  signal stop : boolean := false;
  signal col : unsigned(10 downto 0);
  signal row : unsigned(9 downto 0);
  signal active, hs_in, vs_in, line_tick, frame_tick : std_logic;
  signal frame_ctr : unsigned(7 downto 0);
  signal setup : std_logic := '0';
  signal view : view_t := VIEW_ZERO;
  signal rgb : unsigned(11 downto 0);
  signal hsync, vsync : std_logic;

  function son return std_logic is
  begin
    if SYNC_ACTIVE = 1 then return '1'; end if;
    return '0';
  end function;
  constant S_ON : std_logic := son;
  constant H_BP : natural := H_TOTAL - H_ACTIVE - H_FP - H_SYNC;
  constant V_BP : natural := V_TOTAL - V_ACTIVE - V_FP - V_SYNC;
begin
  clk <= not clk after 12.5 ns when not stop;

  timing : entity work.vga_timing
    generic map (H_ACTIVE => H_ACTIVE, H_FP => H_FP, H_SYNC => H_SYNC, H_TOTAL => H_TOTAL,
                 V_ACTIVE => V_ACTIVE, V_FP => V_FP, V_SYNC => V_SYNC, V_TOTAL => V_TOTAL,
                 SYNC_ACTIVE => SYNC_ACTIVE)
    port map (clk => clk, rst => rst, col => col, row => row, active => active,
              hsync => hs_in, vsync => vs_in, line_tick => line_tick,
              frame_tick => frame_tick, frame_ctr => frame_ctr);

  dut : entity work.gpu_video
    generic map (G_3D => G3D, G_FLAT => FLAT, G_STALL => STALL)
    port map (clk => clk, rst => dut_rst, col => col, row => row, active => active,
              hsync_in => hs_in, vsync_in => vs_in, line_tick => line_tick,
              frame_tick => frame_tick, setup => setup, vw => view, rgb => rgb,
              hsync => hsync, vsync => vsync);

  dut_rst <= rst or rrst;

  stim : process
    variable va : view_t;
  begin
    for i in 1 to 4 loop
      wait until rising_edge(clk);
    end loop;
    rst <= '0';
    for k in 0 to FRAMES - 1 loop
      if SCENARIO = "sequence" then
        va := read_view(VIEW_A & integer'image(k));
      else
        assert SCENARIO = "normal" or SCENARIO = "late" or SCENARIO = "reset"
          report "unknown SCENARIO " & SCENARIO severity failure;
        if SCENARIO = "reset" and k > RESET_FRAME and VIEW_B /= "" then
          va := read_view(VIEW_B);
        else
          va := read_view(VIEW_A);
        end if;
      end if;
      wait until rising_edge(clk) and frame_tick = '1';
      if SCENARIO = "late" and k >= 1 then
        if k = 1 then
          va := read_view(VIEW_B);
          wait until rising_edge(clk) and row = PULSE_ROW - 1 and col = H_TOTAL - 1;
          view <= va;
          setup <= '1';
          wait until rising_edge(clk);
          setup <= '0';
          assert row = PULSE_ROW and col = 0 report "late pulse misplaced" severity failure;
        end if;
      else
        for i in 1 to SETUP_DELAY loop
          wait until rising_edge(clk);
        end loop;
        view <= va;
        setup <= '1';
        wait until rising_edge(clk);
        setup <= '0';
      end if;
    end loop;
    wait;
  end process;

  reset_mid : process
  begin
    if SCENARIO /= "reset" then
      wait;
    end if;
    wait until rising_edge(clk) and rst = '0';
    for k in 0 to RESET_FRAME loop
      wait until rising_edge(clk) and frame_tick = '1';
    end loop;
    wait until rising_edge(clk) and row = 300 and col = 99;
    rrst <= '1';
    for i in 1 to 3 loop
      wait until rising_edge(clk);
    end loop;
    rrst <= '0';
    wait;
  end process;

  capture : process
    file f : text;
    variable l : line;
    variable hs_prev, vs_prev : std_logic := not S_ON;
    variable line_n : integer := -1;
    variable hcnt : integer := -1;
    variable r, c : integer;
    variable frame : natural := 0;
    variable npix : natural := 0;
    variable is_open : boolean := false;
  begin
    wait until rising_edge(clk) and rst = '0';
    loop
      wait until falling_edge(clk);
      if vs_prev = S_ON and vsync /= S_ON then
        line_n := 0;
      end if;
      if hs_prev = S_ON and hsync /= S_ON then
        hcnt := 0;
        if line_n >= 0 then
          line_n := line_n + 1;
        end if;
      elsif hcnt >= 0 then
        hcnt := hcnt + 1;
      end if;
      hs_prev := hsync;
      vs_prev := vsync;
      r := line_n - V_BP;
      c := hcnt - H_BP;
      if line_n >= 0 and r >= 0 and r < V_ACTIVE and hcnt >= 0 and c >= 0 and c < H_ACTIVE then
        if not is_open then
          file_open(f, DUMP_PREFIX & integer'image(frame) & ".rgb12", write_mode);
          is_open := true;
          npix := 0;
        end if;
        assert not is_x(std_logic_vector(rgb))
          report "metavalue at " & integer'image(r) & "," & integer'image(c) severity failure;
        write(l, hex3(rgb));
        writeline(f, l);
        npix := npix + 1;
        if npix = H_ACTIVE * V_ACTIVE then
          file_close(f);
          is_open := false;
          frame := frame + 1;
          if frame = FRAMES then
            write(l, "TB_GPU_VIDEO PASS frames=" & integer'image(frame));
            writeline(output, l);
            stop <= true;
            wait;
          end if;
        end if;
      else
        assert rgb = 0
          report "rgb /= 0 outside the active area at line " & integer'image(line_n)
                 & " hcnt " & integer'image(hcnt) severity failure;
      end if;
    end loop;
  end process;
end architecture;
