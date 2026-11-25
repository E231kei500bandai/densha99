-- tb_bin2bcd: exhaustive check of bin2bcd against decimal digits computed here
-- by integer arithmetic (simulation only; this file may divide).
-- Drafted with generative AI (Claude Opus, Stage 2 coder session).
--
-- Every input 0 .. MAX_IN: start pulse, done exactly BIN_BITS + 1 cycles later,
-- bcd equal to the reference, bcd held until the next done. Then: a start while
-- busy restarts with the new value; a reset mid-conversion gives no done and
-- clears bcd. Ends with "TB_BIN2BCD PASS cycles=<n>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.env.all;

entity tb_bin2bcd is
  generic (BIN_BITS : positive := 8; DIGITS : positive := 3; MAX_IN : natural := 255);
end entity;

architecture sim of tb_bin2bcd is
  signal clk   : std_logic := '0';
  signal rst   : std_logic := '1';
  signal start : std_logic := '0';
  signal bin   : unsigned(BIN_BITS - 1 downto 0) := (others => '0');
  signal bcd   : unsigned(4 * DIGITS - 1 downto 0);
  signal done  : std_logic;
  signal stop  : boolean := false;

  function ref(n : natural) return unsigned is
    variable r : unsigned(4 * DIGITS - 1 downto 0) := (others => '0');
    variable x : natural := n;
  begin
    for d in 0 to DIGITS - 1 loop
      r(4 * d + 3 downto 4 * d) := to_unsigned(x mod 10, 4);
      x := x / 10;
    end loop;
    return r;
  end function;
begin
  clk <= not clk after 12.5 ns when not stop;

  dut : entity work.bin2bcd
    generic map (BIN_BITS => BIN_BITS, DIGITS => DIGITS)
    port map (clk => clk, rst => rst, start => start, bin => bin, bcd => bcd, done => done);

  process
    variable cyc : natural;
    variable held : unsigned(4 * DIGITS - 1 downto 0);
    -- values read after tick are those registered on that edge
    procedure tick is
    begin
      wait until rising_edge(clk);
      wait for 1 ns;
    end procedure;
  begin
    tick;
    tick;
    rst <= '0';
    tick;
    assert bcd = 0 and done = '0' report "reset state" severity failure;
    for n in 0 to MAX_IN loop
      bin <= to_unsigned(n, BIN_BITS);
      start <= '1';
      tick;
      start <= '0';
      bin <= (others => '1');                     -- input is latched on start
      held := bcd;
      cyc := 1;
      while done /= '1' loop
        if n > 0 then
          assert bcd = held report "bcd changed before done" severity failure;
        end if;
        tick;
        cyc := cyc + 1;
        assert cyc <= BIN_BITS + 1 report "done late for " & integer'image(n) severity failure;
      end loop;
      assert cyc = BIN_BITS + 1 report "latency " & integer'image(cyc) severity failure;
      assert bcd = ref(n)
        report "bin2bcd(" & integer'image(n) & ") = " & to_hstring(bcd) & ", want "
               & to_hstring(ref(n)) severity failure;
      tick;
      assert done = '0' report "done longer than one cycle" severity failure;
    end loop;

    -- restart: a second start mid-conversion wins
    bin <= to_unsigned(MAX_IN, BIN_BITS);
    start <= '1';
    tick;
    start <= '0';
    for i in 1 to BIN_BITS / 2 loop
      tick;
    end loop;
    assert done = '0' severity failure;
    bin <= to_unsigned(MAX_IN / 3, BIN_BITS);
    start <= '1';
    tick;
    start <= '0';
    cyc := 1;
    while done /= '1' loop
      tick;
      cyc := cyc + 1;
    end loop;
    assert cyc = BIN_BITS + 1 and bcd = ref(MAX_IN / 3) report "restart" severity failure;

    -- reset mid-conversion: no done, bcd cleared
    bin <= to_unsigned(MAX_IN, BIN_BITS);
    start <= '1';
    tick;
    start <= '0';
    tick;
    tick;
    rst <= '1';
    tick;
    rst <= '0';
    for i in 1 to 2 * BIN_BITS loop
      tick;
      assert done = '0' report "done after reset" severity failure;
      assert bcd = 0 report "bcd not cleared by reset" severity failure;
    end loop;

    report "TB_BIN2BCD PASS cycles=" & integer'image(BIN_BITS + 1);
    stop <= true;
    finish;
  end process;
end architecture;
