-- tb_s4_audio: audio_pwm alone, driven cycle by cycle from a stimulus file; every
-- sample period's sample and its PWM high time are written out for pytest to compare
-- with the twin (tools/densha/audio.py run() and bits()).
-- Drafted with generative AI (Claude Opus, Stage 4 coder session).
--
-- STIM lines, sorted by cycle t (t = rising edges after the first reset is released):
--   N t horn emg_hiss overspeed power_cut gap_blip ok_chirp jingle jingle_go
--        snd from edge t on
--   R t  rst = '1' at edge t (the period count restarts at the next edge)
-- OUTF lines: "S p sample high" when sample period p of the current segment ends
-- (sample = the value the DUT's smp_out takes at that period's last edge, read through
-- an external name; high = edges of period p after which aud_bit was '1'),
-- "R t" at a reset, last line "TB_S4_AUDIO PASS cycles=<N>".
-- Checked here (A_BIT): aud_bit is '0' or '1' after every edge, '1' (pin released) in
-- reset, and its high time in period p equals the sample of period p - 1 capped at
-- TICK, where a sample of 1,023 (the reset value, the top of the anti-pop ramp)
-- means high for the whole period (ruling R62).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use std.env.all;
use work.densha_pkg.all;

entity tb_s4_audio is
  generic (
    STIM : string;
    OUTF : string;
    N    : positive;
    TICK : positive := 1024
  );
end entity;

architecture sim of tb_s4_audio is
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal snd : snd_t := SND_ZERO;
  signal aud_bit : std_logic;
  signal stop : boolean := false;

  function sl(x : integer) return std_logic is
  begin
    if x = 1 then return '1'; end if;
    return '0';
  end function;
begin
  clk <= not clk after 12.5 ns when not stop;

  dut : entity work.audio_pwm
    generic map (TICK_CYCLES => TICK)
    port map (clk => clk, rst => rst, snd => snd, aud_bit => aud_bit);

  b : block
    alias smp is << signal .tb_s4_audio.dut.smp_out : unsigned(9 downto 0) >>;
  begin
    process
      file fi : text open read_mode is STIM;
      file fo : text open write_mode is OUTF;
      variable li, lo : line;
      variable tag : character;
      variable x, nt : integer;
      variable have : boolean := false;
      variable s : snd_t;
      variable loc, p, high, prev_smp : integer := 0;
      variable in_reset : boolean;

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

      procedure step_clk is
      begin
        wait until rising_edge(clk);
        wait for 1 ns;
      end procedure;
    begin
      step_clk;
      step_clk;
      assert aud_bit = '1' report "A_BIT: aud_bit not released ('1') in reset" severity failure;
      fetch;
      loc := 0; high := 0; prev_smp := 1023;
      for t in 0 to N - 1 loop
        rst <= '0';
        in_reset := false;
        while have and nt = t loop
          if tag = 'N' then
            s := snd;
            read(li, x); s.horn := sl(x);
            read(li, x); s.emg_hiss := sl(x);
            read(li, x); s.overspeed := sl(x);
            read(li, x); s.power_cut := sl(x);
            read(li, x); s.gap_blip := sl(x);
            read(li, x); s.ok_chirp := sl(x);
            read(li, x); s.jingle := jingle_t'val(x);
            read(li, x); s.jingle_go := sl(x);
            snd <= s;
          elsif tag = 'R' then
            rst <= '1';
            in_reset := true;
          else
            report "bad STIM tag " & tag severity failure;
          end if;
          fetch;
        end loop;
        step_clk;
        assert aud_bit = '0' or aud_bit = '1'
          report "A_BIT: aud_bit is not a logic level at cycle " & integer'image(t)
          severity failure;
        if in_reset then
          assert aud_bit = '1' report "A_BIT: aud_bit not released in reset" severity failure;
          write(lo, string'("R ")); write(lo, t);
          writeline(fo, lo);
          loc := 0; high := 0; prev_smp := 1023;
        else
          if aud_bit = '1' then
            high := high + 1;
          end if;
          if loc mod TICK = TICK - 1 then
            p := loc / TICK;
            if prev_smp = 1023 then
              assert high = TICK
                report "A_BIT: period " & integer'image(p) & " not released all period"
                severity failure;
            else
              assert high = minimum(prev_smp, TICK)
                report "A_BIT: period " & integer'image(p) & " high " & integer'image(high)
                & " for sample " & integer'image(prev_smp) severity failure;
            end if;
            prev_smp := to_integer(smp);
            write(lo, string'("S ")); write(lo, p);
            write(lo, string'(" ")); write(lo, prev_smp);
            write(lo, string'(" ")); write(lo, high);
            writeline(fo, lo);
            high := 0;
          end if;
          loc := loc + 1;
        end if;
      end loop;
      write(lo, string'("TB_S4_AUDIO PASS cycles=")); write(lo, N);
      writeline(fo, lo);
      stop <= true;
      finish;
    end process;
  end block;
end architecture;
