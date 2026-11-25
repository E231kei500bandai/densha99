-- seven_seg_mux: the eight-digit VMU (architecture §6, ruling R57).
--
-- Starting point: the course leddec16 (Lab 4, Lab-4_leddec16.vhd), which decodes one
-- hex nibble per digit for four digits, its digit select taken from counter bits.
-- What changed: eight anodes instead of four; the scan counter is inside (1 ms slots
-- of SLOT_CYCLES at 40 MHz, digits AN0..AN7 in turn, 125 Hz refresh) with the first
-- BLANK_CYCLES of every slot dark; a glyph code per digit (digits, letters, blank,
-- dash) formatted from vw by mode instead of raw hex; one snapshot of vw per refresh;
-- every output registered. The segment codes for 0..9 are leddec16's, in the same
-- order (seg(6..0) = CA..CG, active-low).
-- Drafted with generative AI (Claude Opus, Stage 4 coder session).
--
-- Twin: tools/densha/sevenseg.py. Per slot (local count c, digit d):
--   c = 0 of digit 0   snap <= the eight glyphs and dots of format(vw)
--   c = BLANK / 2      seg, dp <= digit d's glyph    (the middle of the dark gap, so
--                      at least BLANK/2 - 1 dark cycles on each side; ruling R62)
--   c = BLANK - 1      an <= digit d on
--   c = SLOT - 1       an <= all dark
-- so segments only change while the display is dark and each digit is lit
-- SLOT - BLANK cycles.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;

entity seven_seg_mux is
  generic (
    SLOT_CYCLES  : positive := 40000;   -- 1 ms per digit (1.000 kHz)
    BLANK_CYCLES : positive := 2000     -- 50 us dark at the start of each slot
  );
  port (
    clk : in  std_logic;
    rst : in  std_logic;
    vw  : in  view_t;
    seg : out std_logic_vector(6 downto 0);   -- CA..CG, active-low
    dp  : out std_logic;                      -- active-low
    an  : out std_logic_vector(7 downto 0)    -- active-low, one digit at a time
  );
end entity;

architecture rtl of seven_seg_mux is
  subtype glyph_t is unsigned(4 downto 0);
  type glyphs_t is array (0 to 7) of glyph_t;

  -- glyph codes: 0..9 digits, 10..15 a bad BCD nibble (shown as '-'), then letters
  constant G_BLANK : glyph_t := to_unsigned(16, 5);
  constant G_DASH  : glyph_t := to_unsigned(17, 5);
  constant G_A     : glyph_t := to_unsigned(18, 5);
  constant G_B     : glyph_t := to_unsigned(19, 5);
  constant G_C     : glyph_t := to_unsigned(20, 5);
  constant G_D     : glyph_t := to_unsigned(21, 5);
  constant G_E     : glyph_t := to_unsigned(22, 5);
  constant G_P     : glyph_t := to_unsigned(23, 5);
  constant G_R     : glyph_t := to_unsigned(24, 5);
  constant G_S     : glyph_t := to_unsigned(25, 5);
  constant G_Y     : glyph_t := to_unsigned(26, 5);
  constant G_O     : glyph_t := to_unsigned(27, 5);

  constant GLYPHS_BLANK : glyphs_t := (others => G_BLANK);
  -- the segment change, half way through the dark gap (a shift, not a divide)
  constant SEG_AT : natural := to_integer(shift_right(to_unsigned(BLANK_CYCLES, 17), 1));

  signal slot_cnt : integer range 0 to SLOT_CYCLES - 1 := 0;
  signal dig      : unsigned(2 downto 0) := (others => '0');
  signal snap     : glyphs_t := GLYPHS_BLANK;
  signal snap_dp  : std_logic_vector(7 downto 0) := (others => '0');   -- '1' = dot lit
  signal seg_r    : std_logic_vector(6 downto 0) := (others => '1');
  signal dp_r     : std_logic := '1';
  signal an_r     : std_logic_vector(7 downto 0) := (others => '1');

  function decode(g : glyph_t) return std_logic_vector is
  begin
    case to_integer(g) is
      when 0      => return "0000001";
      when 1      => return "1001111";
      when 2      => return "0010010";
      when 3      => return "0000110";
      when 4      => return "1001100";
      when 5      => return "0100100";
      when 6      => return "0100000";
      when 7      => return "0001111";
      when 8      => return "0000000";
      when 9      => return "0000100";
      when 10 to 15 => return "1111110";   -- bad BCD nibble: '-'
      when 17     => return "1111110";     -- '-'
      when 18     => return "0001000";     -- A
      when 19     => return "1100000";     -- b
      when 20     => return "0110001";     -- C
      when 21     => return "1000010";     -- d
      when 22     => return "0110000";     -- E
      when 23     => return "0011000";     -- P
      when 24     => return "1111010";     -- r
      when 25     => return "0100100";     -- S
      when 26     => return "1000100";     -- y
      when 27     => return "1100010";     -- o
      when others => return "1111111";     -- blank (16, 28..31)
    end case;
  end function;

  function nib(x : unsigned; k : natural) return glyph_t is
  begin
    return resize(x(4 * k + 3 downto 4 * k), 5);
  end function;

  -- n BCD digits of x into g(top downto top - n + 1), leading zeros blanked, the last
  -- digit always shown; a nibble above 9 counts as non-zero
  procedure suppress(x : unsigned; n : natural; top : natural; g : inout glyphs_t) is
    variable lead : boolean := true;
    variable d : glyph_t;
  begin
    for k in n - 1 downto 0 loop
      d := nib(x, k);
      if lead and d = 0 and k > 0 then
        g(top - (n - 1 - k)) := G_BLANK;
      else
        lead := false;
        g(top - (n - 1 - k)) := d;
      end if;
    end loop;
  end procedure;

  function rank_glyph(r : unsigned(2 downto 0)) return glyph_t is
  begin
    case to_integer(r) is
      when 0      => return G_A;
      when 1      => return G_B;
      when 2      => return G_C;
      when 3      => return G_D;
      when 4      => return G_E;
      when others => return G_DASH;
    end case;
  end function;

  function format_glyphs(v : view_t) return glyphs_t is
    variable g : glyphs_t := GLYPHS_BLANK;   -- g(d) is AN d
  begin
    case v.mode is
      when M_CALIB =>
        if v.banner = BN_CONTROLLER_READY then
          g := (7 => G_R, 6 => G_E, 5 => G_D, 4 => G_Y,
                3 => G_P, 2 => G_A, 1 => G_S, 0 => G_S);
        else
          g(7) := G_P;
          g(4) := resize(v.p_notch, 5);
          g(3) := G_B;
          g(0) := resize(v.b_notch, 5);
        end if;
      when M_RESULT =>
        g(7) := rank_glyph(v.rank);
        suppress(v.score_bcd, 6, 5, g);
      when others =>
        if not (v.overspeed = '1' and v.frame_ctr(3) = '1') then
          suppress(v.speed_bcd, 3, 6, g);
        end if;
        if v.dock = '1' then
          if v.err_bcd = 0 then
            g(0 to 3) := (others => to_unsigned(0, 5));
          else
            -- position 3 is always a letter, never a nibble, so a bad nibble's '-'
            -- cannot appear there
            if v.err_over = '1' then
              g(3) := G_O;
            else
              g(3) := G_DASH;
            end if;
            if v.err_bcd(11 downto 8) = 0 then
              g(2) := G_BLANK;
            else
              g(2) := nib(v.err_bcd, 2);
            end if;
            g(1) := nib(v.err_bcd, 1);
            g(0) := nib(v.err_bcd, 0);
          end if;
        elsif v.err_over = '1' then
          g(0 to 3) := (3 => G_O, others => G_DASH);
        else
          for k in 0 to 3 loop
            g(k) := nib(v.dist_bcd, k);
          end loop;
        end if;
    end case;
    return g;
  end function;

  function format_dots(v : view_t) return std_logic_vector is
    variable d : std_logic_vector(7 downto 0) := (others => '0');
  begin
    if v.mode = M_CALIB and v.banner /= BN_CONTROLLER_READY then
      d(1 downto 0) := v.sw(1 downto 0);     -- the two corner switches, as two dots
    end if;
    return d;
  end function;
begin
  assert BLANK_CYCLES >= 3 and SLOT_CYCLES >= BLANK_CYCLES + 2 and SLOT_CYCLES <= 65536
    report "seven_seg_mux: need 3 <= BLANK_CYCLES and BLANK_CYCLES + 2 <= SLOT_CYCLES <= 65536"
    severity failure;

  process (clk)
    variable d : natural range 0 to 7;
  begin
    if rising_edge(clk) then
      if rst = '1' then
        slot_cnt <= 0;
        dig <= (others => '0');
        snap <= GLYPHS_BLANK;
        snap_dp <= (others => '0');
        seg_r <= (others => '1');
        dp_r <= '1';
        an_r <= (others => '1');
      else
        d := to_integer(dig);
        if dig = 0 and slot_cnt = 0 then
          snap <= format_glyphs(vw);
          snap_dp <= format_dots(vw);
        end if;
        if slot_cnt = SEG_AT then
          seg_r <= decode(snap(d));
          dp_r <= not snap_dp(d);
        end if;
        if slot_cnt = BLANK_CYCLES - 1 then
          an_r <= (others => '1');
          an_r(d) <= '0';
        elsif slot_cnt = SLOT_CYCLES - 1 then
          an_r <= (others => '1');
        end if;
        if slot_cnt = SLOT_CYCLES - 1 then
          slot_cnt <= 0;
          dig <= dig + 1;                    -- 7 wraps to 0
        else
          slot_cnt <= slot_cnt + 1;
        end if;
      end if;
    end if;
  end process;

  seg <= seg_r;
  dp  <= dp_r;
  an  <= an_r;
end architecture;
