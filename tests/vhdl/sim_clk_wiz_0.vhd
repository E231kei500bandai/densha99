-- sim_clk_wiz_0: behavioural stand-in for src/xilinx/clk_wiz_0.vhd (simulation only).
-- Drafted with generative AI (Claude Opus, Stage 5 coder session). Starting point: none.
--
-- Same entity name and ports as the course wrapper, so densha_top's component binds to
-- it by default when this file is analysed instead of src/xilinx/.
--   clk_out1  40 MHz (HALF_PERIOD 12.5 ns), first rising edge at the first rising edge
--             of clk_in1; free-running, also while unlocked.
--   locked    counted on clk_out1's rising edges: with sim_lock_hold = '0' it rises
--             2 ns after edge number SIM_LOCK_EDGES - 1 counted from power-up or from
--             the edge after the hold is released (edges at which the hold is seen
--             reset the count), i.e. it is seen '1' after the (SIM_LOCK_EDGES)-th edge
--             following a release; sim_lock_hold = '1' drops it at once.
-- sim_clk_pkg carries the testbench's controls and copies of clk_out1 and locked, so a
-- testbench counts cycles without reaching into the design.

library ieee;
use ieee.std_logic_1164.all;

package sim_clk_pkg is
  constant HALF_PERIOD    : time := 12.5 ns;
  constant SIM_LOCK_EDGES : positive := 100;     -- 2.5 us; a real MMCM takes up to ~100 us
  signal sim_lock_hold : std_logic := '0';       -- driven by the testbench
  signal sim_clk_pix   : std_logic := '0';       -- copy of clk_out1
  signal sim_locked    : std_logic := '0';       -- copy of locked
end package;

library ieee;
use ieee.std_logic_1164.all;
use work.sim_clk_pkg.all;

entity clk_wiz_0 is
port
 (clk_in1           : in     std_logic;
  clk_out1          : out    std_logic;
  locked            : out    std_logic
 );
end clk_wiz_0;

architecture sim of clk_wiz_0 is
  signal c, lk : std_logic := '0';
  signal lk_o : std_logic;
begin
  gen : process
  begin
    wait until rising_edge(clk_in1);
    loop
      c <= '1';
      wait for HALF_PERIOD;
      c <= '0';
      wait for HALF_PERIOD;
    end loop;
  end process;

  lock : process (c)
    variable n : natural := 0;
  begin
    if rising_edge(c) then
      if sim_lock_hold = '1' then
        n := 0;
        lk <= '0';
      elsif n = SIM_LOCK_EDGES - 1 then
        lk <= '1' after 2 ns;
      else
        n := n + 1;
      end if;
    end if;
  end process;

  lk_o <= lk and not sim_lock_hold;
  clk_out1 <= c;
  locked <= lk_o;
  sim_clk_pix <= c;
  sim_locked <= lk_o;
end architecture;
