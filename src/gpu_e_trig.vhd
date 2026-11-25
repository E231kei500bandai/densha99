-- gpu_trig: sine and cosine of a yaw step from the quarter-wave ROM (architecture §7b,
-- the instance transform; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals tables.SIN[a] and tables.COS[a] (Q1.14) for every a of 12 bits, which the
-- twin's units.rot and scene.box_z read. Boundary: sin and cos when v_out is high,
-- TRIG_LAT = 4 cycles after a with v_in.
--
-- The ROM holds SIN[0 .. 1023]; the quarter turn SIN[1024] = 2^14 is a compare and a
-- constant. With a = 1024 k + i: sin a = (Q[i], Q[1024 - i], -Q[i], -Q[1024 - i])[k],
-- cos a = sin(a + 1024). Port A reads the sine's entry, port B the cosine's.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_trig is
  generic (G_FLAT : boolean := false);
  port (
    clk   : in  std_logic;
    v_in  : in  std_logic;
    a     : in  yaw_t;
    v_out : out std_logic;
    sin   : out trig_t;
    cos   : out trig_t
  );
end entity;

architecture rtl of gpu_trig is
  constant QL : natural := G_YAW_LOG2 - 2;            -- 10: entries in a quarter
  constant ONE : integer := 2 ** G_TRIG_FRAC;
  subtype qidx_t is unsigned(QL - 1 downto 0);

  -- quadrant k and index i of an angle: (ROM index, use the constant 1.0, negate)
  procedure split(x : in yaw_t; idx : out qidx_t; full : out std_logic; neg : out std_logic) is
    variable k : unsigned(1 downto 0) := x(QL + 1 downto QL);
    variable i : qidx_t := x(QL - 1 downto 0);
  begin
    neg := k(1);
    if k(0) = '0' then
      idx := i;  full := '0';                         -- Q[i]
    else
      if i = 0 then
        idx := (others => '0'); full := '1';           -- Q[1024] = 1.0
      else
        idx := (not i) + 1; full := '0';               -- Q[1024 - i]
      end if;
    end if;
  end procedure;

  signal ra_s, ra_c : qidx_t := (others => '0');
  signal rd_s, rd_c : std_logic_vector(G_TRIG_BITS - 2 downto 0);
  type flags_t is array (1 to 3) of std_logic_vector(0 to 3);   -- full_s, neg_s, full_c, neg_c
  signal fl : flags_t := (others => (others => '0'));
  signal vv : std_logic_vector(1 to 4) := (others => '0');
  signal s_r, c_r : trig_t := (others => '0');

  function value(rd : std_logic_vector; full, neg : std_logic) return trig_t is
    variable v : trig_t;
  begin
    if full = '1' then
      v := to_signed(ONE, G_TRIG_BITS);
    else
      v := signed('0' & rd);
    end if;
    if neg = '1' then
      v := -v;
    end if;
    return v;
  end function;
begin
  rom : entity work.gpu_mem_sine
    generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => v_in, ra0 => ra_s, rd0 => rd_s,
              re1 => v_in, ra1 => ra_c, rd1 => rd_c);

  -- the ROM addresses are combinational from a (the ROM registers them)
  process (a)
    variable i : qidx_t;
    variable f, n : std_logic;
  begin
    split(a, i, f, n);
    ra_s <= i;
    split(a + 2 ** QL, i, f, n);
    ra_c <= i;
  end process;

  process (clk)
    variable i : qidx_t;
    variable fs, ns, fc, nc : std_logic;
  begin
    if rising_edge(clk) then
      split(a, i, fs, ns);
      split(a + 2 ** QL, i, fc, nc);
      fl(1) <= fs & ns & fc & nc;
      fl(2) <= fl(1);
      fl(3) <= fl(2);
      vv <= v_in & vv(1 to 3);
      -- the ROM's data is here three cycles after the address: stage 4 registers
      s_r <= value(rd_s, fl(3)(0), fl(3)(1));
      c_r <= value(rd_c, fl(3)(2), fl(3)(3));
    end if;
  end process;

  v_out <= vv(4);
  sin <= s_r;
  cos <= c_r;
end architecture;
