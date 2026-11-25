-- tb_vga_timing: checks vga_timing against architecture §2/§6 and ruling R33.
-- Drafted with generative AI (Claude Opus, Stage 1 coder session).
--
-- Checks, every cycle, against an independent position model and with run-length
-- counters that do not share the model's logic:
--   reset holds (V_ACTIVE, 0) with everything inactive; the first cycle out of
--   reset is frame_tick at (V_ACTIVE, 0) with frame_ctr = 0; col/row never exceed
--   H_TOTAL-1 / V_TOTAL-1; per frame: H_ACTIVE*V_ACTIVE active cycles, V_TOTAL
--   line_ticks, one frame_tick H_TOTAL*V_TOTAL cycles after the last; every hsync
--   pulse H_SYNC cycles starting at col H_ACTIVE+H_FP; every vsync pulse
--   V_SYNC*H_TOTAL cycles starting at row V_ACTIVE+V_FP, col 0; frame_ctr steps by
--   one exactly on frame_tick. A second reset mid-frame repeats the reset checks.
-- Ends with "TB_VGA_TIMING PASS"; any failed check stops the run (severity failure).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.env.all;

entity tb_vga_timing is
  generic (
    H_ACTIVE : positive; H_FP : positive; H_SYNC : positive; H_TOTAL : positive;
    V_ACTIVE : positive; V_FP : positive; V_SYNC : positive; V_TOTAL : positive;
    SYNC_ACTIVE : natural;
    FRAMES : positive := 2              -- full frames checked after each reset
  );
end entity;

architecture sim of tb_vga_timing is
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal col : unsigned(10 downto 0);
  signal row : unsigned(9 downto 0);
  signal active, hsync, vsync, line_tick, frame_tick : std_logic;
  signal frame_ctr : unsigned(7 downto 0);
  signal stop : boolean := false;

  function on_lvl return std_logic is
  begin
    if SYNC_ACTIVE = 1 then return '1'; end if;
    return '0';
  end function;
  constant SON : std_logic := on_lvl;
begin
  clk <= not clk after 12.5 ns when not stop;

  dut : entity work.vga_timing
    generic map (H_ACTIVE => H_ACTIVE, H_FP => H_FP, H_SYNC => H_SYNC, H_TOTAL => H_TOTAL,
                 V_ACTIVE => V_ACTIVE, V_FP => V_FP, V_SYNC => V_SYNC, V_TOTAL => V_TOTAL,
                 SYNC_ACTIVE => SYNC_ACTIVE)
    port map (clk => clk, rst => rst, col => col, row => row, active => active,
              hsync => hsync, vsync => vsync, line_tick => line_tick,
              frame_tick => frame_tick, frame_ctr => frame_ctr);

  process
    variable mc, mr : integer;            -- model position
    variable mf : integer;                -- model frame counter
    variable n_act, n_lt, n_ft : integer;
    variable since_ft : integer;
    variable hs_run, vs_run : integer;
    variable cycles : integer := 0;
    variable frames_seen : integer;

    procedure check_reset_state is
    begin
      assert col = 0 and row = V_ACTIVE
        report "reset: position not (V_ACTIVE, 0)" severity failure;
      assert active = '0' and line_tick = '0' and frame_tick = '0'
        report "reset: active or a tick asserted" severity failure;
      assert hsync = not SON and vsync = not SON
        report "reset: sync asserted" severity failure;
      assert frame_ctr = 0 report "reset: frame_ctr not 0" severity failure;
    end procedure;

    procedure run_from_reset is
    begin
      -- sample on falling edges: outputs are registers on the rising edge
      wait until falling_edge(clk);
      check_reset_state;
      wait until falling_edge(clk);
      check_reset_state;
      rst <= '0';
      wait until falling_edge(clk);
      assert frame_tick = '1' and col = 0 and row = V_ACTIVE and frame_ctr = 0
        report "first cycle after reset is not frame_tick at (V_ACTIVE, 0)" severity failure;
      mc := 0; mr := V_ACTIVE; mf := 0;
      n_act := 0; n_lt := 0; n_ft := 1; since_ft := 0; hs_run := 0; vs_run := 0;
      frames_seen := 0;
      while frames_seen < FRAMES loop
        wait until falling_edge(clk);
        cycles := cycles + 1;
        since_ft := since_ft + 1;
        -- model
        if mc = H_TOTAL - 1 then
          mc := 0;
          if mr = V_TOTAL - 1 then mr := 0; else mr := mr + 1; end if;
        else
          mc := mc + 1;
        end if;
        assert to_integer(col) <= H_TOTAL - 1 and to_integer(row) <= V_TOTAL - 1
          report "counter out of range" severity failure;
        assert to_integer(col) = mc and to_integer(row) = mr
          report "position " & integer'image(to_integer(row)) & "," & integer'image(to_integer(col))
                 & " expected " & integer'image(mr) & "," & integer'image(mc) severity failure;
        -- active
        assert (active = '1') = (mc < H_ACTIVE and mr < V_ACTIVE)
          report "active wrong" severity failure;
        if active = '1' then n_act := n_act + 1; end if;
        -- line_tick
        assert (line_tick = '1') = (mc = H_ACTIVE) report "line_tick wrong" severity failure;
        if line_tick = '1' then n_lt := n_lt + 1; end if;
        -- hsync run length and start column
        if hsync = SON then
          if hs_run = 0 then
            assert mc = H_ACTIVE + H_FP report "hsync starts at wrong column" severity failure;
          end if;
          hs_run := hs_run + 1;
        else
          if hs_run /= 0 then
            assert hs_run = H_SYNC report "hsync pulse " & integer'image(hs_run) & " cycles"
              severity failure;
          end if;
          hs_run := 0;
        end if;
        -- vsync run length and start
        if vsync = SON then
          if vs_run = 0 then
            assert mr = V_ACTIVE + V_FP and mc = 0 report "vsync starts at wrong place"
              severity failure;
          end if;
          vs_run := vs_run + 1;
        else
          if vs_run /= 0 then
            assert vs_run = V_SYNC * H_TOTAL
              report "vsync pulse " & integer'image(vs_run) & " cycles" severity failure;
          end if;
          vs_run := 0;
        end if;
        -- frame_tick, frame_ctr
        if frame_tick = '1' then
          assert mc = 0 and mr = V_ACTIVE report "frame_tick at wrong place" severity failure;
          assert since_ft = H_TOTAL * V_TOTAL
            report "frame period " & integer'image(since_ft) severity failure;
          assert n_act = H_ACTIVE * V_ACTIVE
            report "active cycles per frame " & integer'image(n_act) severity failure;
          assert n_lt = V_TOTAL report "line_ticks per frame " & integer'image(n_lt)
            severity failure;
          mf := (mf + 1) mod 256;
          since_ft := 0; n_act := 0; n_lt := 0;
          frames_seen := frames_seen + 1;
        else
          assert not (mc = 0 and mr = V_ACTIVE) report "missing frame_tick" severity failure;
        end if;
        assert to_integer(frame_ctr) = mf report "frame_ctr " & integer'image(to_integer(frame_ctr))
          & " expected " & integer'image(mf) severity failure;
      end loop;
    end procedure;

  begin
    run_from_reset;
    -- run into the middle of a frame, then reset again
    for i in 1 to 123 * H_TOTAL + 456 loop
      wait until falling_edge(clk);
    end loop;
    rst <= '1';
    wait until falling_edge(clk);
    run_from_reset;
    report "TB_VGA_TIMING PASS cycles=" & integer'image(cycles);
    stop <= true;
    finish;
  end process;
end architecture;
