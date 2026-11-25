-- gpu_div: the restoring shift-subtract divider of triangle setup and the near clip
-- (architecture §7b; tools/densha/gpu/consts.py SETUP_SCHEDULE; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals units.udiv(n, d, NB, QB) -> (q, r) for every n, d > 0 whose quotient fits QB
-- bits (the twin asserts it). Boundary: q and r when done is high.
--
-- A quotient known to fit QB bits lets the divider start with the remainder n >> QB,
-- which is below d exactly when it fits (the leading NB - QB steps of the full
-- restoring division only shift bits in), then take QB steps, one quotient bit a
-- cycle, MSB first. The remainder register is DB + 1 bits: below 2d after a shift.
-- Timing: start is sampled at one edge (load); the QB steps follow at the next QB
-- edges; done is high for one cycle after the last step, with q and r held until
-- the next start. So a division takes QB + 1 cycles from start to done.
-- Longest-path candidate (Stage 1b draft H2c, the 46-bit numerator divider stage):
-- one step is a DB+1-bit subtract, its sign and a 2:1 mux into rem, all registered
-- in rem / q below; the numerator's bits leave a shift register (num), never a wide
-- shifter.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity gpu_div is
  generic (
    NB : positive;      -- numerator bits
    DB : positive;      -- divisor bits
    QB : positive       -- quotient bits (the quotient is known to fit)
  );
  port (
    clk   : in  std_logic;
    start : in  std_logic;
    n     : in  unsigned(NB - 1 downto 0);
    d     : in  unsigned(DB - 1 downto 0);
    done  : out std_logic;
    q     : out unsigned(QB - 1 downto 0);
    r     : out unsigned(DB - 1 downto 0)
  );
end entity;

architecture rtl of gpu_div is
  constant TOPB : natural := NB - QB;            -- bits of n >> QB
  signal rem_r : unsigned(DB downto 0) := (others => '0');
  signal div_r : unsigned(DB downto 0) := (others => '0');
  signal num   : unsigned(QB - 1 downto 0) := (others => '0');   -- the low QB bits of n, MSB first
  signal q_r   : unsigned(QB - 1 downto 0) := (others => '0');
  signal cnt   : natural range 0 to QB := 0;      -- steps left
  signal done_r : std_logic := '0';
begin
  assert NB > QB report "gpu_div: NB must exceed QB" severity failure;
  assert TOPB <= DB + 1 report "gpu_div: n >> QB must fit the remainder register" severity failure;

  process (clk)
    variable t : unsigned(DB + 1 downto 0);
  begin
    if rising_edge(clk) then
      done_r <= '0';
      if start = '1' then
        rem_r <= resize(n(NB - 1 downto QB), DB + 1);
        num <= n(QB - 1 downto 0);
        div_r <= resize(d, DB + 1);
        q_r <= (others => '0');
        cnt <= QB;
      elsif cnt > 0 then
        t := rem_r(DB downto 0) & num(QB - 1);
        if t >= ('0' & div_r) then
          rem_r <= resize(t - ('0' & div_r), DB + 1);
          q_r <= q_r(QB - 2 downto 0) & '1';
        else
          rem_r <= t(DB downto 0);
          q_r <= q_r(QB - 2 downto 0) & '0';
        end if;
        num <= shift_left(num, 1);
        cnt <= cnt - 1;
        if cnt = 1 then
          done_r <= '1';
        end if;
      end if;
    end if;
  end process;

  done <= done_r;
  q <= q_r;
  r <= rem_r(DB - 1 downto 0);
end architecture;
