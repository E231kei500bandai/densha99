-- tb_s3_chain: console_input -> train_physics -> game_fsm in a closed loop on a
-- scripted game, one record per frame for pytest to compare with the twin
-- (tools/densha/game_drive.py run()).
-- Drafted with generative AI (Claude Opus, Stage 3 coder session).
--
-- Cycle convention as tb_s2_chain: cycle 0 follows the first rising edge after
-- reset; the tb drives a value "in cycle c" just after edge c. Frame k's
-- frame_tick is in cycle k*F (from vga_timing when USE_VGA). Pin events
-- "E cycle word" are applied in their cycle. Without USE_VGA, frame k's blink
-- (bit 2 of k) and frame_ctr (k mod 256) are driven from cycle k*F + 1.
-- run_en, pos_clr, ats_brake and strobe_en come from game_fsm (one frame late by
-- construction: physics reads them at its next step).
--
-- Checks every frame: console done at frame_tick + 1, physics done once, game done
-- once, the whole chain (frame_tick to game done) within 1 + 256 + 4 096 cycles.
-- OUTF lines, at game done:
--   F k vel pos_q(hex) led run_en pos_clr ats_brake strobe_en <28 view fields>
--     <8 snd fields> chain
-- Ends with "TB_S3_CHAIN PASS frames=<n> chain_max=<m>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use std.env.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;

entity tb_s3_chain is
  generic (
    STIM            : string;
    OUTF            : string;
    F               : positive := 128;
    DEB             : positive := 8;
    USE_DEFAULT_DEB : boolean := false;
    USE_VGA         : boolean := false
  );
end entity;

architecture sim of tb_s3_chain is
  constant CHAIN_BUDGET : natural := 1 + 256 + 4096;
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal sw_raw : std_logic_vector(15 downto 0) := (others => '0');
  signal btnc_raw, btnu_raw : std_logic := '0';
  signal frame_tick, blink : std_logic;
  signal tb_tick, tb_blink : std_logic := '0';
  signal fctr, tb_fctr : unsigned(7 downto 0) := (others => '0');
  signal strobe_en, run_en, pos_clr, ats_brake : std_logic;
  signal sw, gap_mask, led : std_logic_vector(15 downto 0);
  signal btnc, btnu, eb_armed, eb_dump, c_done : std_logic;
  signal p_notch : unsigned(2 downto 0);
  signal b_notch : unsigned(3 downto 0);
  signal led_rgb_r : std_logic_vector(1 downto 0);
  signal vel : unsigned(25 downto 0);
  signal pos_mm : unsigned(23 downto 0);
  signal speed_bcd : unsigned(11 downto 0);
  signal power_cut, p_done, g_done : std_logic;
  signal vw : view_t;
  signal snd : snd_t;
  signal stop : boolean := false;

  function sl(x : integer) return std_logic is
  begin
    if x = 1 then return '1'; end if;
    return '0';
  end function;

  function b2i(x : std_logic) return integer is
  begin
    if x = '1' then return 1; end if;
    return 0;
  end function;
begin
  clk <= not clk after 12.5 ns when not stop;

  g_def : if USE_DEFAULT_DEB generate
    con : entity work.console_input
      port map (clk => clk, rst => rst, sw_raw => sw_raw, btnc_raw => btnc_raw,
                btnu_raw => btnu_raw, frame_tick => frame_tick, strobe_en => strobe_en,
                blink => blink, sw => sw, btnc => btnc, btnu => btnu, p_notch => p_notch,
                b_notch => b_notch, eb_armed => eb_armed, eb_dump => eb_dump,
                gap_mask => gap_mask, led => led, led_rgb_r => led_rgb_r, done => c_done);
  end generate;

  g_gen : if not USE_DEFAULT_DEB generate
    con : entity work.console_input
      generic map (DEB_CYCLES => DEB)
      port map (clk => clk, rst => rst, sw_raw => sw_raw, btnc_raw => btnc_raw,
                btnu_raw => btnu_raw, frame_tick => frame_tick, strobe_en => strobe_en,
                blink => blink, sw => sw, btnc => btnc, btnu => btnu, p_notch => p_notch,
                b_notch => b_notch, eb_armed => eb_armed, eb_dump => eb_dump,
                gap_mask => gap_mask, led => led, led_rgb_r => led_rgb_r, done => c_done);
  end generate;

  g_vga : if USE_VGA generate
    signal col : unsigned(10 downto 0);
    signal row : unsigned(9 downto 0);
    signal active, hsync, vsync, line_tick : std_logic;
  begin
    vt : entity work.vga_timing
      generic map (H_ACTIVE => H_ACTIVE, H_FP => H_FP, H_SYNC => H_SYNC, H_TOTAL => H_TOTAL,
                   V_ACTIVE => V_ACTIVE, V_FP => V_FP, V_SYNC => V_SYNC, V_TOTAL => V_TOTAL,
                   SYNC_ACTIVE => SYNC_ACTIVE)
      port map (clk => clk, rst => rst, col => col, row => row, active => active,
                hsync => hsync, vsync => vsync, line_tick => line_tick,
                frame_tick => frame_tick, frame_ctr => fctr);
    blink <= fctr(2);
  end generate;

  g_tb : if not USE_VGA generate
    frame_tick <= tb_tick;
    blink <= tb_blink;
    fctr <= tb_fctr;
  end generate;

  phys : entity work.train_physics
    port map (clk => clk, rst => rst, step => c_done, run_en => run_en, pos_clr => pos_clr,
              p_notch => p_notch, b_notch => b_notch, eb_dump => eb_dump,
              ats_brake => ats_brake, vel => vel, pos_mm => pos_mm, speed_bcd => speed_bcd,
              power_cut => power_cut, done => p_done);

  game : entity work.game_fsm
    port map (clk => clk, rst => rst, step => p_done, sw => sw, btnc => btnc, btnu => btnu,
              p_notch => p_notch, b_notch => b_notch, eb_armed => eb_armed,
              eb_dump => eb_dump, gap_mask => gap_mask, vel => vel, pos_mm => pos_mm,
              speed_bcd => speed_bcd, power_cut => power_cut, frame_ctr => fctr,
              run_en => run_en, pos_clr => pos_clr, ats_brake => ats_brake,
              strobe_en => strobe_en, vw => vw, snd => snd, done => g_done);

  process
    alias pos_q is << signal .tb_s3_chain.phys.pos_q : unsigned(39 downto 0) >>;
    file fi : text open read_mode is STIM;
    file fo : text open write_mode is OUTF;
    variable li, lo : line;
    variable tag : character;
    variable sf, sn, nfr : integer;
    variable has_ev : boolean;
    variable ev_c, ev_w : integer;
    variable c, cc, k, chain_max, frames_out, ft_seen : integer;
    variable p_n, g_n : integer;
    variable ft_c : std_logic;

    procedure tick is
    begin
      wait until rising_edge(clk);
      wait for 1 ns;
    end procedure;

    procedure next_event is
    begin
      has_ev := false;
      while not endfile(fi) loop
        readline(fi, li);
        if li'length > 0 then
          read(li, tag);
          if tag = 'E' then
            read(li, ev_c); read(li, ev_w);
            has_ev := true;
            return;
          end if;
        end if;
      end loop;
    end procedure;
  begin
    readline(fi, li);
    read(li, tag);
    assert tag = 'S' report "stimulus must start with S" severity failure;
    read(li, sf); read(li, sn); read(li, nfr);
    assert sf = F report "stimulus F differs from generic F" severity failure;
    if not USE_DEFAULT_DEB then
      assert sn = DEB report "stimulus N differs from generic DEB" severity failure;
    else
      assert sn = DEBOUNCE_CYCLES report "stimulus N is not DEBOUNCE_CYCLES" severity failure;
    end if;
    next_event;

    tick;
    tick;
    c := -1;
    chain_max := 0;
    frames_out := 0;
    ft_seen := -1;
    p_n := 0;
    g_n := 0;
    rst <= '0';
    loop
      while has_ev and ev_c <= c loop
        sw_raw <= std_logic_vector(to_unsigned(ev_w mod 65536, 16));
        btnc_raw <= sl((ev_w / 65536) mod 2);
        btnu_raw <= sl((ev_w / 131072) mod 2);
        next_event;
      end loop;
      if c >= 0 and c mod F = 0 and c / F < nfr then
        tb_tick <= '1';
      else
        tb_tick <= '0';
      end if;
      if c >= 0 and c mod F = 1 and c / F < nfr then
        tb_blink <= sl((c / F / 4) mod 2);
        tb_fctr <= to_unsigned((c / F) mod 256, 8);
      end if;
      wait for 1 ns;
      ft_c := frame_tick;
      tick;
      cc := c + 1;
      assert c_done = ft_c report "console done is not frame_tick + 1" severity failure;
      if c_done = '1' then
        if ft_seen >= 0 then
          assert p_n = 1 and g_n = 1 report "frame " & integer'image(ft_seen)
            & ": physics or game done not exactly once" severity failure;
        end if;
        ft_seen := ft_seen + 1;
        p_n := 0;
        g_n := 0;
      end if;
      if p_done = '1' then
        p_n := p_n + 1;
      end if;
      if g_done = '1' then
        g_n := g_n + 1;
        k := cc / F;
        if cc - k * F > chain_max then chain_max := cc - k * F; end if;
        assert cc - k * F <= CHAIN_BUDGET report "chain over budget" severity failure;
        write(lo, string'("F ")); write(lo, k);
        write(lo, string'(" ")); write(lo, to_integer(vel));
        write(lo, string'(" ")); write(lo, to_hstring(pos_q));
        write(lo, string'(" ")); write(lo, to_integer(unsigned(led)));
        write(lo, string'(" ")); write(lo, b2i(run_en));
        write(lo, string'(" ")); write(lo, b2i(pos_clr));
        write(lo, string'(" ")); write(lo, b2i(ats_brake));
        write(lo, string'(" ")); write(lo, b2i(strobe_en));
        for fld in 0 to VIEW_FIELDS - 1 loop
          write(lo, string'(" ")); write(lo, to_integer(view_field(vw, fld)));
        end loop;
        write(lo, string'(" ")); write(lo, b2i(snd.horn));
        write(lo, string'(" ")); write(lo, b2i(snd.emg_hiss));
        write(lo, string'(" ")); write(lo, b2i(snd.overspeed));
        write(lo, string'(" ")); write(lo, b2i(snd.power_cut));
        write(lo, string'(" ")); write(lo, b2i(snd.gap_blip));
        write(lo, string'(" ")); write(lo, b2i(snd.ok_chirp));
        write(lo, string'(" ")); write(lo, jingle_t'pos(snd.jingle));
        write(lo, string'(" ")); write(lo, b2i(snd.jingle_go));
        write(lo, string'(" ")); write(lo, cc - k * F);
        writeline(fo, lo);
        frames_out := frames_out + 1;
      end if;
      exit when cc >= nfr * F;
      c := cc;
    end loop;
    report "TB_S3_CHAIN PASS frames=" & integer'image(frames_out)
           & " chain_max=" & integer'image(chain_max);
    stop <= true;
    finish;
  end process;
end architecture;
