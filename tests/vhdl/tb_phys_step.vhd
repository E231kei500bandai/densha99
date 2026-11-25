-- tb_phys_step: train_physics driven one step per row of a stimulus file, the
-- result of every step written out for pytest to compare with the twin.
-- Drafted with generative AI (Claude Opus, Stage 2 coder session).
--
-- STIM rows: "p b eb_dump ats run_en pos_clr" (decimal). For each row: inputs
-- driven, one step pulse, wait for done; the cycles from step to done must be
-- at most PHYS_STEP_BUDGET (256, architecture §2) and vel at most VEL_MAX.
-- OUT lines: "F <row> <vel> <pos_q hex> <speed_bcd hex> <power_cut> <cycles>".
-- SCENARIO:
--   "normal"  as above.
--   "busy"    a second step pulse 3 cycles after each step: ignored (one done).
--   "reset"   at row RST_ROW, rst for one cycle 5 cycles after the step: no done
--             for that row, every output zero; the line is "R <row>" and the run
--             continues from rest.
-- Ends with "TB_PHYS_STEP PASS rows=<n> max_cycles=<m>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use std.env.all;

entity tb_phys_step is
  generic (
    STIM     : string;
    OUTF     : string;
    VEL_MAX  : natural;
    SCENARIO : string := "normal";
    RST_ROW  : natural := 0;
    GAP      : natural := 2
  );
end entity;

architecture sim of tb_phys_step is
  constant PHYS_STEP_BUDGET : natural := 256;
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal step, run_en, pos_clr, eb_dump, ats_brake : std_logic := '0';
  signal p_notch : unsigned(2 downto 0) := (others => '0');
  signal b_notch : unsigned(3 downto 0) := (others => '0');
  signal vel : unsigned(25 downto 0);
  signal pos_mm : unsigned(23 downto 0);
  signal speed_bcd : unsigned(11 downto 0);
  signal power_cut, done : std_logic;
  signal stop : boolean := false;

  function sl(x : integer) return std_logic is
  begin
    if x = 1 then return '1'; end if;
    return '0';
  end function;
begin
  clk <= not clk after 12.5 ns when not stop;

  dut : entity work.train_physics
    port map (clk => clk, rst => rst, step => step, run_en => run_en, pos_clr => pos_clr,
              p_notch => p_notch, b_notch => b_notch, eb_dump => eb_dump,
              ats_brake => ats_brake, vel => vel, pos_mm => pos_mm, speed_bcd => speed_bcd,
              power_cut => power_cut, done => done);

  process
    alias pos_q is << signal .tb_phys_step.dut.pos_q : unsigned(39 downto 0) >>;
    file fi : text open read_mode is STIM;
    file fo : text open write_mode is OUTF;
    variable li, lo : line;
    variable p, b, eb, at, re, pc : integer;
    variable row, cyc, worst : natural := 0;
    variable dones : natural;

    procedure tick is
    begin
      wait until rising_edge(clk);
      wait for 1 ns;
      if done = '1' then
        dones := dones + 1;
      end if;
    end procedure;
  begin
    tick;
    tick;
    rst <= '0';
    tick;
    assert vel = 0 and pos_q = 0 and speed_bcd = 0 and power_cut = '0' and done = '0'
      report "reset state" severity failure;
    while not endfile(fi) loop
      readline(fi, li);
      read(li, p); read(li, b); read(li, eb); read(li, at); read(li, re); read(li, pc);
      p_notch <= to_unsigned(p, 3);
      b_notch <= to_unsigned(b, 4);
      eb_dump <= sl(eb); ats_brake <= sl(at); run_en <= sl(re); pos_clr <= sl(pc);
      step <= '1';
      dones := 0;
      tick;
      step <= '0';
      -- inputs are latched on step: scramble them
      p_notch <= "111" - to_unsigned(p, 3); b_notch <= to_unsigned(15 - b, 4);
      eb_dump <= not sl(eb); ats_brake <= not sl(at); run_en <= not sl(re); pos_clr <= not sl(pc);
      cyc := 1;
      if SCENARIO = "reset" and row = RST_ROW then
        for i in 1 to 4 loop tick; end loop;
        rst <= '1';
        tick;
        rst <= '0';
        for i in 1 to 2 * PHYS_STEP_BUDGET loop
          tick;
        end loop;
        assert dones = 0 report "done after reset" severity failure;
        assert vel = 0 and pos_q = 0 and pos_mm = 0 and speed_bcd = 0 and power_cut = '0'
          report "outputs not zero after reset" severity failure;
        write(lo, string'("R ")); write(lo, row);
        writeline(fo, lo);
      else
        while dones = 0 loop
          if SCENARIO = "busy" and cyc = 3 then
            step <= '1';
          else
            step <= '0';
          end if;
          tick;
          cyc := cyc + 1;
          assert cyc <= PHYS_STEP_BUDGET report "step over budget" severity failure;
        end loop;
        step <= '0';
        if cyc > worst then worst := cyc; end if;
        assert vel <= VEL_MAX report "vel above VEL_MAX" severity failure;
        assert pos_mm = pos_q(39 downto 16) report "pos_mm is not pos_q(39:16)" severity failure;
        write(lo, string'("F ")); write(lo, row);
        write(lo, string'(" ")); write(lo, to_integer(vel));
        write(lo, string'(" ")); write(lo, to_hstring(pos_q));
        write(lo, string'(" ")); write(lo, to_hstring(speed_bcd));
        write(lo, string'(" ")); write(lo, std_logic'image(power_cut));
        write(lo, string'(" ")); write(lo, cyc);
        writeline(fo, lo);
        for i in 1 to GAP + 2 * PHYS_STEP_BUDGET * boolean'pos(SCENARIO = "busy") loop
          tick;
        end loop;
        assert dones = 1 report "done count " & integer'image(dones) severity failure;
      end if;
      row := row + 1;
    end loop;
    report "TB_PHYS_STEP PASS rows=" & integer'image(row) & " max_cycles=" & integer'image(worst);
    stop <= true;
    finish;
  end process;
end architecture;
