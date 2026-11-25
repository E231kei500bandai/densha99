-- gpu_mul: a registered signed multiplier for DSP48E1 inference (architecture §1.4,
-- §7a; tools/densha/gpu/consts.py DSP_UNITS; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals the twin's `*` on two integers of AW and BW signed bits. Boundary: p, LAT
-- cycles after a and b (LAT 2: operand registers, product register; LAT 3 adds the
-- middle register a cascade of four DSPs needs at 40 MHz). Operands wider than 25 x 18
-- build a cascade of DSP48E1 (two for 25 x 36, four for 36 x 36): what the DSP_UNITS
-- table charges for each use; Vivado decides the split. en freezes every register
-- (a clock enable, and the simulation skips the work).
-- Longest-path candidate (Stage 1b draft H2c, the G1/G2 36 x 36 cascades into the
-- row-start adds): with LAT 3 the product is registered twice (m_r, p_r) before any
-- add uses it; the adders that follow take p, never the multiplier's own output.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity gpu_mul is
  generic (
    AW  : positive;
    BW  : positive;
    LAT : positive := 2
  );
  port (
    clk : in  std_logic;
    en  : in  std_logic;
    a   : in  signed(AW - 1 downto 0);
    b   : in  signed(BW - 1 downto 0);
    p   : out signed(AW + BW - 1 downto 0)
  );
end entity;

architecture rtl of gpu_mul is
  signal a_r : signed(AW - 1 downto 0) := (others => '0');
  signal b_r : signed(BW - 1 downto 0) := (others => '0');
  signal m_r : signed(AW + BW - 1 downto 0) := (others => '0');
  signal p_r : signed(AW + BW - 1 downto 0) := (others => '0');
begin
  assert LAT = 2 or LAT = 3 report "gpu_mul: LAT is 2 or 3" severity failure;

  process (clk)
  begin
    if rising_edge(clk) then
      if en = '1' then
        a_r <= a;
        b_r <= b;
        if LAT = 3 then
          m_r <= a_r * b_r;
          p_r <= m_r;
        else
          p_r <= a_r * b_r;
        end if;
      end if;
    end if;
  end process;

  p <= p_r;
end architecture;
