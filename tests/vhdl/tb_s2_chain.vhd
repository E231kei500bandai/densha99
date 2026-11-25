-- tb_s2_chain: console_input -> train_physics on a scripted drive, one record
-- per frame for pytest to compare with the twin (tools/densha/drive.py).
-- Drafted with generative AI (Claude Opus, Stage 2 coder session).
--
-- Cycle convention (as in the twin): cycle 0 follows the first rising edge
-- after reset; "cycle c" is the time between edges c and c+1; the tb drives
-- a value "in cycle c" just after edge c. Frame k's frame_tick is in cycle
-- k*F (from vga_timing when USE_VGA, which is exactly that). Pin events
-- "E cycle word" are applied in their cycle; frame k's "C" line (strobe_en,
-- run_en, pos_clr, ats) and, without USE_VGA, blink = bit 2 of k are driven
-- from cycle k*F + 1. The default DEBOUNCE_CYCLES is used when USE_DEFAULT_DEB.
--
-- Checks every cycle: console outputs other than led/led_rgb_r change only on
-- the edge after a frame_tick, console done is that edge's pulse, the two RGB
-- reds are equal, physics done arrives within 1 + 256 cycles of frame_tick.
-- OUTF lines:
--   F k sw btnc btnu p b armed dump gap led vel pos_q(hex) speed_bcd(hex) power_cut chain
--     at physics done; chain = cycles from frame_tick to physics done
--   G k n   cycles LD16/LD17 red was lit in edges k*F+2 .. (k+1)*F+1
--   R k     reset (RST_AT >= 0) in cycle RST_AT: every output zero after the reset
--           edge, then the timeline restarts at cycle -1 with the pins held;
--           frames are numbered on from k.
-- Ends with "TB_S2_CHAIN PASS frames=<n> chain_max=<m>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use std.env.all;
use work.densha_const_pkg.all;

entity tb_s2_chain is
  generic (
    STIM            : string;
    OUTF            : string;
    VEL_MAX         : natural;
    F               : positive := 64;
    DEB             : positive := 8;
    USE_DEFAULT_DEB : boolean := false;
    USE_VGA         : boolean := false;
    RST_AT          : integer := -1
  );
end entity;

architecture sim of tb_s2_chain is
  constant CHAIN_BUDGET : natural := 1 + 256;
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal sw_raw : std_logic_vector(15 downto 0) := (others => '0');
  signal btnc_raw, btnu_raw : std_logic := '0';
  signal frame_tick, blink : std_logic;
  signal tb_tick, tb_blink : std_logic := '0';
  signal strobe_en, run_en, pos_clr, ats_brake : std_logic := '0';
  signal sw, gap_mask, led : std_logic_vector(15 downto 0);
  signal btnc, btnu, eb_armed, eb_dump, c_done : std_logic;
  signal p_notch : unsigned(2 downto 0);
  signal b_notch : unsigned(3 downto 0);
  signal led_rgb_r : std_logic_vector(1 downto 0);
  signal vel : unsigned(25 downto 0);
  signal pos_mm : unsigned(23 downto 0);
  signal speed_bcd : unsigned(11 downto 0);
  signal power_cut, p_done : std_logic;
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
    signal fctr : unsigned(7 downto 0);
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
  end generate;

  phys : entity work.train_physics
    port map (clk => clk, rst => rst, step => c_done, run_en => run_en, pos_clr => pos_clr,
              p_notch => p_notch, b_notch => b_notch, eb_dump => eb_dump,
              ats_brake => ats_brake, vel => vel, pos_mm => pos_mm, speed_bcd => speed_bcd,
              power_cut => power_cut, done => p_done);

  process
    alias pos_q is << signal .tb_s2_chain.phys.pos_q : unsigned(39 downto 0) >>;
    file fe : text open read_mode is STIM;     -- pin events
    file fc : text open read_mode is STIM;     -- frame controls
    file fo : text open write_mode is OUTF;
    variable le, lc, lo : line;
    variable tag : character;
    variable sf, sn, nfr : integer;
    variable has_ev : boolean;
    variable ev_c, ev_w : integer;
    variable c, cc, k, kbase, nloc, chain_max, frames_out, rgb_n : integer;
    variable cs, en, pc, at : integer;
    variable ft_c : std_logic;
    variable snap, snap_prev : std_logic_vector(44 downto 0);
    variable stable_ok : boolean;

    procedure tick is
    begin
      wait until rising_edge(clk);
      wait for 1 ns;
    end procedure;

    procedure next_event is
    begin
      has_ev := false;
      while not endfile(fe) loop
        readline(fe, le);
        if le'length > 0 then
          read(le, tag);
          if tag = 'E' then
            read(le, ev_c); read(le, ev_w);
            has_ev := true;
            return;
          end if;
        end if;
      end loop;
    end procedure;

    procedure next_ctrl is
    begin
      loop
        assert not endfile(fc) report "too few C lines" severity failure;
        readline(fc, lc);
        if lc'length > 0 then
          read(lc, tag);
          if tag = 'C' then
            read(lc, cs); read(lc, en); read(lc, pc); read(lc, at);
            return;
          end if;
        end if;
      end loop;
    end procedure;

    impure function snapshot_vec return std_logic_vector is
    begin
      return sw & btnc & btnu & std_logic_vector(p_notch) & std_logic_vector(b_notch)
             & eb_armed & eb_dump & gap_mask & c_done & "0";
    end function;

    procedure all_zero is
    begin
      assert unsigned(sw) = 0 and btnc = '0' and btnu = '0' and p_notch = 0 and b_notch = 0
             and eb_armed = '0' and eb_dump = '0' and unsigned(gap_mask) = 0
             and unsigned(led) = 0 and led_rgb_r = "00" and c_done = '0'
        report "console not zero after reset" severity failure;
      assert vel = 0 and pos_q = 0 and speed_bcd = 0 and power_cut = '0' and p_done = '0'
        report "physics not zero after reset" severity failure;
    end procedure;
  begin
    -- header
    readline(fc, lc);
    read(lc, tag);
    assert tag = 'S' report "stimulus must start with S" severity failure;
    read(lc, sf); read(lc, sn); read(lc, nfr);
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
    kbase := 0;
    chain_max := 0;
    frames_out := 0;
    rgb_n := 0;
    snap_prev := (others => '0');
    rst <= '0';
    loop
      -- in cycle c
      nloc := nfr - kbase;                       -- frames in this timeline
      while has_ev and ev_c <= c loop
        sw_raw <= std_logic_vector(to_unsigned(ev_w mod 65536, 16));
        btnc_raw <= sl((ev_w / 65536) mod 2);
        btnu_raw <= sl((ev_w / 131072) mod 2);
        next_event;
      end loop;
      if c >= 0 and c mod F = 0 and c / F < nloc then
        tb_tick <= '1';
      else
        tb_tick <= '0';
      end if;
      if c >= 0 and c mod F = 1 and c / F < nloc then
        next_ctrl;
        strobe_en <= sl(cs); run_en <= sl(en); pos_clr <= sl(pc); ats_brake <= sl(at);
        tb_blink <= sl((c / F / 4) mod 2);
      end if;
      if RST_AT >= 0 and c = RST_AT and kbase = 0 then
        rst <= '1';
      end if;
      wait for 1 ns;
      ft_c := frame_tick;

      tick;
      cc := c + 1;                                -- now in cycle cc, after edge cc
      if RST_AT >= 0 and c = RST_AT and kbase = 0 then
        rst <= '0';
        all_zero;
        kbase := c / F + 1;
        write(lo, string'("R ")); write(lo, kbase);
        writeline(fo, lo);
        assert not has_ev report "pin events after the reset are not supported" severity failure;
        c := -1;
        rgb_n := 0;
        snap_prev := (others => '0');
        next;
      end if;

      -- console outputs move only on the edge after frame_tick
      snap := snapshot_vec;
      assert c_done = ft_c report "console done is not frame_tick + 1" severity failure;
      if ft_c = '0' then
        assert snap(44 downto 2) = snap_prev(44 downto 2)
          report "console output changed outside frame_tick at cycle " & integer'image(cc)
          severity failure;
      end if;
      snap_prev := snap;
      assert led_rgb_r(0) = led_rgb_r(1) report "RGB reds differ" severity failure;

      if p_done = '1' then
        k := cc / F;
        if cc - k * F > chain_max then chain_max := cc - k * F; end if;
        assert cc - k * F <= CHAIN_BUDGET report "chain over budget" severity failure;
        assert vel <= VEL_MAX report "vel above VEL_MAX" severity failure;
        assert pos_mm = pos_q(39 downto 16) report "pos_mm is not pos_q(39:16)" severity failure;
        write(lo, string'("F ")); write(lo, kbase + k);
        write(lo, string'(" ")); write(lo, to_integer(unsigned(sw)));
        write(lo, string'(" ")); write(lo, b2i(btnc));
        write(lo, string'(" ")); write(lo, b2i(btnu));
        write(lo, string'(" ")); write(lo, to_integer(p_notch));
        write(lo, string'(" ")); write(lo, to_integer(b_notch));
        write(lo, string'(" ")); write(lo, b2i(eb_armed));
        write(lo, string'(" ")); write(lo, b2i(eb_dump));
        write(lo, string'(" ")); write(lo, to_integer(unsigned(gap_mask)));
        write(lo, string'(" ")); write(lo, to_integer(unsigned(led)));
        write(lo, string'(" ")); write(lo, to_integer(vel));
        write(lo, string'(" ")); write(lo, to_hstring(pos_q));
        write(lo, string'(" ")); write(lo, to_hstring(speed_bcd));
        write(lo, string'(" ")); write(lo, b2i(power_cut));
        write(lo, string'(" ")); write(lo, cc - k * F);
        writeline(fo, lo);
        frames_out := frames_out + 1;
      end if;

      -- RGB lit count per frame window: edges k*F+2 .. (k+1)*F+1
      if cc >= 2 then
        rgb_n := rgb_n + b2i(led_rgb_r(0));
        if (cc - 1) mod F = 0 and cc > F then
          write(lo, string'("G ")); write(lo, kbase + (cc - 1) / F - 1);
          write(lo, string'(" ")); write(lo, rgb_n);
          writeline(fo, lo);
          rgb_n := 0;
        end if;
      end if;

      exit when cc >= nloc * F + 1;
      c := cc;
    end loop;
    report "TB_S2_CHAIN PASS frames=" & integer'image(frames_out)
           & " chain_max=" & integer'image(chain_max);
    stop <= true;
    finish;
  end process;
end architecture;
