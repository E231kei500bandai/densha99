-- tb_render_frame: drive densha_render from vga_timing with views read from
-- files, and dump frames as .rgb12 (one 3-hex-digit pixel per line).
-- Drafted with generative AI (Claude Opus, Stage 1 coder session).
--
-- Pixels are located from the renderer's OUTPUT sync, not from RENDER_LATENCY:
-- after the end of a vsync pulse, the line count steps at each end of an hsync
-- pulse; active row r is line V_BP + r and active column c is H_BP + c cycles
-- after that hsync end. So a misaligned rgb or sync fails the compare, whatever
-- the constant says. Every cycle outside the active area must show rgb = 0;
-- every active pixel must be free of metavalues.
--
-- Scenarios (generic SCENARIO):
--   normal   setup(A) at frame_tick + SETUP_DELAY in the first vblank
--   nosetup  no setup at all (reset view)
--   restart  setup(A), then setup(B) RESTART_GAP cycles later
--   defer    setup(A) as normal; at row 300 of frame 0 a one-cycle setup(B)
--            with the view input put back to A at once
--   sequence frame k is drawn from view file VIEW_A & k (k = 0 .. FRAMES-1),
--            each set up SETUP_DELAY cycles after the frame_tick before it
--   late     setup(A) as normal; in the vblank after frame 0, setup(B) seen by
--            the renderer at (PULSE_ROW, PULSE_COL)
--   restart_div / restart_mul
--            setup(A), then setup(B) the cycle the divider is at iteration 6 /
--            the multiplier holds its second operand pair (ob_k = 1, ob_ph = 1)
--   rreset   setup(A) as normal; the renderer alone (not vga_timing) is reset
--            for 3 cycles seen at (300, RESET_COL) of frame 0
-- Frames 0 .. FRAMES-1 after reset are dumped to DUMP_PREFIX<n>.rgb12.
-- Budgets (external names into the DUT): frame setup <= FRAME_SETUP_BUDGET and
-- idle by the line_tick of row V_TOTAL-1; line setup <= LINE_SETUP_BUDGET.
-- Ends with "TB_RENDER PASS fs_max=<n> ls_max=<n>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use std.env.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.tb_util_pkg.all;

entity tb_render_frame is
  generic (
    VIEW_A      : string;
    VIEW_B      : string := "";
    DUMP_PREFIX : string;
    SCENARIO    : string := "normal";
    FRAMES      : positive := 1;
    SETUP_DELAY : natural := 4353;      -- 1 + 256 + 4096: the upstream chain's worst case
    RESTART_GAP : positive := 20;
    PULSE_ROW   : natural := 0;
    PULSE_COL   : natural := 0;
    RESET_COL   : natural := 100
  );
end entity;

architecture sim of tb_render_frame is
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal rrst : std_logic := '0';                  -- renderer-only reset
  signal dut_rst : std_logic;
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

  dut : entity work.densha_render
    port map (clk => clk, rst => dut_rst, col => col, row => row, active => active,
              hsync_in => hs_in, vsync_in => vs_in, line_tick => line_tick,
              setup => setup, vw => view, rgb => rgb, hsync => hsync, vsync => vsync);

  dut_rst <= rst or rrst;

  -- ------------------------------------------------------------ stimulus
  stim : process
    variable va, vb : view_t;
    variable pr, pc : natural;
    alias ob_it is << signal .tb_render_frame.dut.ob_it : natural >>;
    alias ob_k  is << signal .tb_render_frame.dut.ob_k  : natural >>;
    alias ob_ph is << signal .tb_render_frame.dut.ob_ph : natural >>;

    procedure pulse(v : view_t) is
    begin
      view <= v;
      setup <= '1';
      wait until rising_edge(clk);
      setup <= '0';
    end procedure;
  begin
    if SCENARIO = "sequence" then
      for i in 1 to 4 loop
        wait until rising_edge(clk);
      end loop;
      rst <= '0';
      for k in 0 to FRAMES - 1 loop
        va := read_view(VIEW_A & integer'image(k));
        wait until rising_edge(clk) and frame_tick = '1';
        for i in 1 to SETUP_DELAY loop
          wait until rising_edge(clk);
        end loop;
        pulse(va);
      end loop;
      wait;
    end if;
    va := read_view(VIEW_A);
    if VIEW_B'length > 0 then
      vb := read_view(VIEW_B);
    else
      vb := va;
    end if;
    for i in 1 to 4 loop
      wait until rising_edge(clk);
    end loop;
    rst <= '0';
    wait until rising_edge(clk) and frame_tick = '1';
    if SCENARIO = "nosetup" then
      wait;
    end if;
    for i in 1 to SETUP_DELAY loop
      wait until rising_edge(clk);
    end loop;
    pulse(va);
    if SCENARIO = "restart" then
      for i in 1 to RESTART_GAP - 1 loop
        wait until rising_edge(clk);
      end loop;
      pulse(vb);
    elsif SCENARIO = "restart_div" then
      wait until rising_edge(clk) and ob_it = 6;
      pulse(vb);
    elsif SCENARIO = "restart_mul" then
      wait until rising_edge(clk) and ob_k = 1 and ob_ph = 1;
      pulse(vb);
    elsif SCENARIO = "late" then
      -- setup is registered by the renderer one cycle after the tb drives it, so
      -- wait for the position just before the one the renderer is to see
      if PULSE_COL = 0 then
        pr := PULSE_ROW - 1;
        pc := H_TOTAL - 1;
      else
        pr := PULSE_ROW;
        pc := PULSE_COL - 1;
      end if;
      wait until rising_edge(clk) and frame_tick = '1';
      wait until rising_edge(clk) and row = pr and col = pc;
      pulse(vb);
      assert row = PULSE_ROW and col = PULSE_COL report "late pulse misplaced" severity failure;
    elsif SCENARIO = "rreset" then
      wait until rising_edge(clk) and row = 300 and col = RESET_COL - 1;
      rrst <= '1';
      for i in 1 to 3 loop
        wait until rising_edge(clk);
      end loop;
      rrst <= '0';
    elsif SCENARIO = "defer" then
      view <= va;
      wait until rising_edge(clk) and row = 300 and col = 0;
      pulse(vb);
      view <= va;                       -- the input moves on; the latched B must stay
    else
      assert SCENARIO = "normal" report "unknown SCENARIO " & SCENARIO severity failure;
    end if;
    wait;
  end process;

  -- ------------------------------------------------------- capture and dump
  capture : process
    file f : text;
    variable l : line;
    variable hs_prev, vs_prev : std_logic := not S_ON;
    variable line_n : integer := -1;      -- hsync ends since the end of vsync; -1 = none yet
    variable hcnt : integer := -1;        -- cycles since the end of hsync
    variable r, c : integer;
    variable frame : natural := 0;
    variable npix : natural := 0;
    variable is_open : boolean := false;
  begin
    wait until rising_edge(clk) and rst = '0';
    loop
      wait until falling_edge(clk);
      -- sync edge tracking on the renderer's outputs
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

      r := line_n - V_BP;                 -- the hsync end numbered V_BP + r starts row r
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
            wait until falling_edge(clk);
            report "TB_RENDER CAPTURED " & integer'image(frame);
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

  -- ----------------------------------------------------------- budgets
  budgets : process
    alias fs_done   is << signal .tb_render_frame.dut.fs_done   : std_logic >>;
    alias fs_busy   is << signal .tb_render_frame.dut.fs_busy   : std_logic >>;
    alias fs_cycles is << signal .tb_render_frame.dut.fs_cycles : unsigned(15 downto 0) >>;
    alias ls_done   is << signal .tb_render_frame.dut.ls_done   : std_logic >>;
    alias ls_cycles is << signal .tb_render_frame.dut.ls_cycles : unsigned(8 downto 0) >>;
    variable fs_max, ls_max, fs_runs, ls_runs, ls_frame : natural := 0;
  begin
    wait until rising_edge(clk) and rst = '0';
    while not stop loop
      wait until falling_edge(clk) or stop;
      exit when stop;
      if fs_done = '1' then
        fs_runs := fs_runs + 1;
        report "TB_FS " & integer'image(to_integer(fs_cycles));
        if to_integer(fs_cycles) > fs_max then fs_max := to_integer(fs_cycles); end if;
        assert to_integer(fs_cycles) <= FRAME_SETUP_BUDGET
          report "frame setup took " & integer'image(to_integer(fs_cycles)) severity failure;
      end if;
      if ls_done = '1' then
        ls_runs := ls_runs + 1;
        if to_integer(ls_cycles) > ls_max then ls_max := to_integer(ls_cycles); end if;
        if to_integer(ls_cycles) > ls_frame then ls_frame := to_integer(ls_cycles); end if;
        assert to_integer(ls_cycles) <= LINE_SETUP_BUDGET
          report "line setup took " & integer'image(to_integer(ls_cycles)) severity failure;
      end if;
      if frame_tick = '1' and ls_frame > 0 then
        report "TB_LS " & integer'image(ls_frame);      -- worst line setup of the frame just drawn
        ls_frame := 0;
      end if;
      if line_tick = '1' and row = V_TOTAL - 1 then
        assert fs_busy = '0' report "frame setup still busy at row V_TOTAL-1" severity failure;
      end if;
    end loop;
    if ls_frame > 0 then
      report "TB_LS " & integer'image(ls_frame);
    end if;
    assert fs_runs >= 1 and ls_runs >= V_ACTIVE report "setup phases did not run" severity failure;
    report "TB_RENDER PASS fs_max=" & integer'image(fs_max) & " ls_max=" & integer'image(ls_max)
           & " fs_runs=" & integer'image(fs_runs) & " ls_runs=" & integer'image(ls_runs);
    finish;
  end process;

end architecture;
