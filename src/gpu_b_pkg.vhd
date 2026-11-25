-- gpu_pkg: hand-written types, widths and combinational helpers of the 3D engine
-- (architecture §7b, ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point:
-- none. Every number comes from gpu_const_pkg (generated from tools/densha/gpu/).
--
-- Functions here are combinational pieces the pipelines register around. Equals,
-- function by function (the boundary is each function's return value):
--   bitlen       units.bitlen_vec      priority encoder, position of the top one + 1
--   depth_code   units.depth_code      12-bit depth of the true 1/w = iw * 2^-s
--   rec_index    units.pixel_reciprocal the ROM index m - 2048 and the exponent e
--   sat_s        hw width checks        a signed value saturated to a narrower format

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;

package gpu_pkg is

  subtype iw_t    is unsigned(G_IW_BITS - 1 downto 0);          -- interpolated 1/w, 20 bits
  subtype depth_t is unsigned(G_DEPTH_BITS - 1 downto 0);       -- stored depth code, 12 bits
  subtype rz_t    is unsigned(G_RZ_BITS - 1 downto 0);          -- floor(2^30 / z), 20 bits
  subtype c12_t   is unsigned(G_COLOUR_BITS - 1 downto 0);      -- RGB444
  subtype yaw_t   is unsigned(G_YAW_LOG2 - 1 downto 0);         -- 4,096 steps a turn
  subtype trig_t  is signed(G_TRIG_BITS - 1 downto 0);          -- Q1.14
  subtype faddr_t is unsigned(16 downto 0);                     -- buffer word 0 .. 83,999

  -- bits for 0 .. x
  function ubits(x : natural) return positive;
  -- position of the leading one + 1 (0 for 0), over the low `n` bits of a
  function bitlen(a : unsigned; n : natural) return natural;
  function depth_code(iw : iw_t; s : natural) return depth_t;
  -- the reciprocal ROM index (m - 2048, 11 bits) and the exponent e of iw >= 1
  procedure rec_index(iw : in iw_t; idx : out unsigned(10 downto 0); e : out natural);
  -- the buffer word of (x, y): y * 400 + x by shift-adds
  function faddr(x : natural; y : natural) return faddr_t;

end package;

package body gpu_pkg is

  function ubits(x : natural) return positive is
    variable n : positive := 1;
  begin
    while n < 31 and 2 ** n <= x loop
      n := n + 1;
    end loop;
    return n;
  end function;

  function bitlen(a : unsigned; n : natural) return natural is
    variable v : unsigned(a'length - 1 downto 0) := a;
  begin
    for k in n - 1 downto 0 loop
      if v(k) = '1' then
        return k + 1;
      end if;
    end loop;
    return 0;
  end function;

  -- units.depth_code: field = log2(iw) - s - DEPTH_E_BIAS, stored plus one; 8 mantissa
  -- bits below the leading one; code 1 for anything farther than the field's floor
  function depth_code(iw : iw_t; s : natural) return depth_t is
    variable e  : natural;
    variable ex : integer;
    variable m  : unsigned(G_IW_BITS - 1 downto 0);
    variable c  : depth_t;
  begin
    e := bitlen(iw, G_IW_BITS) - 1;
    ex := e - s - G_DEPTH_E_BIAS;
    if e >= G_DEPTH_MANT_BITS then
      m := shift_right(iw, e - G_DEPTH_MANT_BITS);
    else
      m := shift_left(iw, G_DEPTH_MANT_BITS - e);
    end if;
    if ex < 0 then
      return to_unsigned(1, G_DEPTH_BITS);
    end if;
    c := to_unsigned(ex + 1, G_DEPTH_BITS - G_DEPTH_MANT_BITS) & m(G_DEPTH_MANT_BITS - 1 downto 0);
    return c;
  end function;

  -- units.pixel_reciprocal: m is the 12-bit mantissa of iw rounded to nearest (iw
  -- shifted up when shorter), at most 4095; the ROM entry is REC_PIX[m - 2048]
  procedure rec_index(iw : in iw_t; idx : out unsigned(10 downto 0); e : out natural) is
    variable ee : natural;
    variable m  : unsigned(G_IW_BITS downto 0);
  begin
    ee := bitlen(iw, G_IW_BITS) - 1;
    if ee >= 12 then
      m := shift_right(('0' & iw) + shift_left(to_unsigned(1, G_IW_BITS + 1), ee - 12), ee - 11);
    else
      m := shift_left('0' & iw, 11 - ee);
    end if;
    if m > 4095 then
      m := to_unsigned(4095, m'length);
    end if;
    idx := resize(m - 2048, 11);
    e := ee;
  end procedure;

  function faddr(x : natural; y : natural) return faddr_t is
    variable yy : faddr_t := to_unsigned(y, 17);
  begin
    return shift_left(yy, 8) + shift_left(yy, 7) + shift_left(yy, 4) + to_unsigned(x, 17);
  end function;

end package body;
