-- tb_s4_seg: seven_seg_mux alone, driven cycle by cycle from a stimulus file; every
-- change of (an, seg, dp) is written out for pytest to compare with the twin
-- (tools/densha/sevenseg.py scan()).
-- Drafted with generative AI (Claude Opus, Stage 4 coder session).
--
-- STIM lines, sorted by cycle t (t = rising edges after reset is released):
--   V t mode banner speed dist err err_over dock overspeed frame_ctr p b sw score rank
--        vw from edge t on
--   R t  rst = '1' at edge t
-- OUTF lines: "C t an seg dp" after edge t when any of them changed;
-- last line "TB_S4_SEG PASS cycles=<N>".
-- Checked here on every cycle: at most one anode on (A_ONEHOT); seg and dp change
-- only with every anode dark for at least BLANK/2 - 1 cycles before the change and
-- from it until the next anode lights (A_GHOST, ruling R62); a reset edge is exempt.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use std.env.all;
use work.densha_pkg.all;

entity tb_s4_seg is
  generic (
    STIM  : string;
    OUTF  : string;
    N     : positive;
    SLOT  : positive := 40000;
    BLANK : positive := 2000
  );
end entity;

architecture sim of tb_s4_seg is
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal vw : view_t := VIEW_ZERO;
  signal seg : std_logic_vector(6 downto 0);
  signal dp : std_logic;
  signal an : std_logic_vector(7 downto 0);
  signal stop : boolean := false;

  function sl(x : integer) return std_logic is
  begin
    if x = 1 then return '1'; end if;
    return '0';
  end function;

  function zeros(v : std_logic_vector) return natural is
    variable k : natural := 0;
  begin
    for i in v'range loop
      if v(i) = '0' then k := k + 1; end if;
    end loop;
    return k;
  end function;
begin
  clk <= not clk after 12.5 ns when not stop;

  dut : entity work.seven_seg_mux
    generic map (SLOT_CYCLES => SLOT, BLANK_CYCLES => BLANK)
    port map (clk => clk, rst => rst, vw => vw, seg => seg, dp => dp, an => an);

  process
    file fi : text open read_mode is STIM;
    file fo : text open write_mode is OUTF;
    variable li, lo : line;
    variable tag : character;
    variable x, nt : integer;
    variable have : boolean := false;
    variable an_q : std_logic_vector(7 downto 0);
    variable seg_q : std_logic_vector(6 downto 0);
    variable dp_q : std_logic;
    variable v : view_t;
    variable in_reset : boolean;
    variable dark, pend_t : integer := 0;
    variable pending : boolean := false;
    constant HALF : integer := BLANK / 2;

    procedure fetch is
    begin
      have := false;
      while not endfile(fi) loop
        readline(fi, li);
        if li'length > 0 then
          read(li, tag);
          read(li, nt);
          have := true;
          return;
        end if;
      end loop;
    end procedure;

    procedure tick is
    begin
      wait until rising_edge(clk);
      wait for 1 ns;
    end procedure;
  begin
    tick;
    tick;
    assert an = x"FF" and seg = "1111111" and dp = '1'
      report "outputs not dark in reset" severity failure;
    rst <= '0';
    an_q := an; seg_q := seg; dp_q := dp;
    fetch;
    for t in 0 to N - 1 loop
      rst <= '0';
      in_reset := false;
      while have and nt = t loop
        if tag = 'V' then
          v := vw;
          read(li, x); v.mode := mode_t'val(x);
          read(li, x); v.banner := banner_t'val(x);
          read(li, x); v.speed_bcd := to_unsigned(x, 12);
          read(li, x); v.dist_bcd := to_unsigned(x, 16);
          read(li, x); v.err_bcd := to_unsigned(x, 12);
          read(li, x); v.err_over := sl(x);
          read(li, x); v.dock := sl(x);
          read(li, x); v.overspeed := sl(x);
          read(li, x); v.frame_ctr := to_unsigned(x, 8);
          read(li, x); v.p_notch := to_unsigned(x, 3);
          read(li, x); v.b_notch := to_unsigned(x, 4);
          read(li, x); v.sw := std_logic_vector(to_unsigned(x, 16));
          read(li, x); v.score_bcd := to_unsigned(x, 24);
          read(li, x); v.rank := to_unsigned(x, 3);
          vw <= v;
        elsif tag = 'R' then
          rst <= '1';
          in_reset := true;
        else
          report "bad STIM tag " & tag severity failure;
        end if;
        fetch;
      end loop;
      tick;
      assert zeros(an) <= 1
        report "A_ONEHOT: two digits on at cycle " & integer'image(t) severity failure;
      if in_reset then
        dark := 0;
        pending := false;
      else
        if seg /= seg_q or dp /= dp_q then
          assert an = x"FF" and an_q = x"FF" and dark >= HALF - 1
            report "A_GHOST: segments changed too soon after a digit at cycle "
            & integer'image(t) severity failure;
          pending := true;
          pend_t := t;
        end if;
        if an = x"FF" then
          dark := dark + 1;
        else
          if pending then
            assert t - pend_t >= HALF - 1
              report "A_GHOST: a digit lit too soon after a segment change at cycle "
              & integer'image(t) severity failure;
            pending := false;
          end if;
          dark := 0;
        end if;
      end if;
      if an /= an_q or seg /= seg_q or dp /= dp_q then
        write(lo, string'("C ")); write(lo, t);
        write(lo, string'(" ")); write(lo, to_integer(unsigned(an)));
        write(lo, string'(" ")); write(lo, to_integer(unsigned(seg)));
        write(lo, string'(" ")); write(lo, to_integer(unsigned'('0' & dp)));
        writeline(fo, lo);
      end if;
      an_q := an; seg_q := seg; dp_q := dp;
    end loop;
    write(lo, string'("TB_S4_SEG PASS cycles=")); write(lo, N);
    writeline(fo, lo);
    stop <= true;
    finish;
  end process;
end architecture;
