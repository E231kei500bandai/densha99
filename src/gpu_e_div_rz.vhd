-- gpu_div_rz: the reciprocal-depth divider, rz = floor(2^30 / z), unrolled, one
-- result a cycle (architecture §7b; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals units.udiv_vec(RZ_NUM_LOG2, z) and units.rz_of(z) for Z_NEAR <= z < 2^19.
-- Boundary: rz_out when v_out is high, 21 cycles after z_in with v_in (the twin's
-- 'projection divider 21' in COST.vertex_latency).
--
-- The numerator 2^30 has one bit set, so the quotient-fits start (gpu_div) begins with
-- the remainder 2^30 >> 20 = 2^10, below every z >= 2048, and the 20 steps shift in
-- zeros. Stage 0 registers z; stages 1..20 each take one quotient bit: a 21-bit
-- subtract, its sign and a mux, registered (that register breaks the path).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_div_rz is
  port (
    clk    : in  std_logic;
    v_in   : in  std_logic;
    z_in   : in  unsigned(G_CAM_Z_BITS - 2 downto 0);    -- 0 < z < 2^19 (only z >= Z_NEAR is used)
    v_out  : out std_logic;
    rz_out : out rz_t
  );
end entity;

architecture rtl of gpu_div_rz is
  constant QB : natural := G_RZ_BITS;                    -- 20 quotient bits
  constant ZB : natural := G_CAM_Z_BITS - 1;             -- 19 divisor bits
  type rem_t is array (0 to QB) of unsigned(ZB downto 0);
  type div_t is array (0 to QB) of unsigned(ZB - 1 downto 0);
  type quo_t is array (0 to QB) of unsigned(QB - 1 downto 0);
  signal rm : rem_t := (others => (others => '0'));
  signal dv : div_t := (others => (others => '0'));
  signal qq : quo_t := (others => (others => '0'));
  signal vv : std_logic_vector(0 to QB) := (others => '0');
begin
  assert G_RZ_NUM_LOG2 - QB = 10 and 2 ** 10 < G_Z_NEAR
    report "gpu_div_rz: the quotient-fits start needs 2^30 >> 20 below Z_NEAR" severity failure;

  process (clk)
    variable t : unsigned(ZB + 1 downto 0);
  begin
    if rising_edge(clk) then
      -- stage 0: the remainder 2^10, the divisor, a zero quotient
      vv(0) <= v_in;
      if v_in = '1' then
        rm(0) <= to_unsigned(2 ** (G_RZ_NUM_LOG2 - QB), ZB + 1);
        dv(0) <= z_in;
        qq(0) <= (others => '0');
      end if;
      for i in 1 to QB loop
        vv(i) <= vv(i - 1);
        if vv(i - 1) = '1' then
          t := rm(i - 1) & '0';
          if t >= ("00" & dv(i - 1)) then
            rm(i) <= resize(t - ("00" & dv(i - 1)), ZB + 1);
            qq(i) <= qq(i - 1)(QB - 2 downto 0) & '1';
          else
            rm(i) <= t(ZB downto 0);
            qq(i) <= qq(i - 1)(QB - 2 downto 0) & '0';
          end if;
          dv(i) <= dv(i - 1);
        end if;
      end loop;
    end if;
  end process;

  v_out  <= vv(QB);
  rz_out <= qq(QB);
end architecture;
