-- tb_s3_fsm: game_fsm alone, one stimulus line per step, one record per step for
-- pytest to compare with the twin (tools/densha/game_cases.py).
-- Drafted with generative AI (Claude Opus, Stage 3 coder session).
--
-- STIM lines:
--   I sw btnc btnu p b armed dump gap vel pos speed_bcd power_cut frame_ctr
--        inputs driven in cycle c, step pulsed in cycle c; done must come within
--        FSM_BUDGET (4 096, architecture §2) and exactly once before cycle c + PERIOD
--   B ...  the same with a second step pulse in cycle c + 3 (ignored: one done)
--   M      no step for PERIOD cycles: no done, every output held
--   R      rst for one cycle: every output at its reset value after it
-- Between items the outputs must not move (registered; valid until the next done).
-- OUTF lines: "O n run_en pos_clr ats_brake strobe_en <28 view fields> <8 snd fields>
-- cycles", "M n", "R n". Ends with "TB_S3_FSM PASS items=<n> max_cycles=<m>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use std.env.all;
use work.densha_pkg.all;

entity tb_s3_fsm is
  generic (
    STIM   : string;
    OUTF   : string;
    PERIOD : positive := 64
  );
end entity;

architecture sim of tb_s3_fsm is
  constant FSM_BUDGET : natural := 4096;
  signal clk : std_logic := '0';
  signal rst : std_logic := '1';
  signal step : std_logic := '0';
  signal sw, gap_mask : std_logic_vector(15 downto 0) := (others => '0');
  signal btnc, btnu, eb_armed, eb_dump, power_cut : std_logic := '0';
  signal p_notch : unsigned(2 downto 0) := (others => '0');
  signal b_notch : unsigned(3 downto 0) := (others => '0');
  signal vel : unsigned(25 downto 0) := (others => '0');
  signal pos_mm : unsigned(23 downto 0) := (others => '0');
  signal speed_bcd : unsigned(11 downto 0) := (others => '0');
  signal frame_ctr : unsigned(7 downto 0) := (others => '0');
  signal run_en, pos_clr, ats_brake, strobe_en, done : std_logic;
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

  dut : entity work.game_fsm
    port map (clk => clk, rst => rst, step => step, sw => sw, btnc => btnc, btnu => btnu,
              p_notch => p_notch, b_notch => b_notch, eb_armed => eb_armed,
              eb_dump => eb_dump, gap_mask => gap_mask, vel => vel, pos_mm => pos_mm,
              speed_bcd => speed_bcd, power_cut => power_cut, frame_ctr => frame_ctr,
              run_en => run_en, pos_clr => pos_clr, ats_brake => ats_brake,
              strobe_en => strobe_en, vw => vw, snd => snd, done => done);

  process
    file fi : text open read_mode is STIM;
    file fo : text open write_mode is OUTF;
    variable li, lo : line;
    variable tag : character;
    variable x : integer;
    variable n, cyc, max_cyc, dones : integer := 0;
    variable vw_hold : view_t;
    variable snd_hold : snd_t;
    variable ctl_hold : std_logic_vector(3 downto 0);
    variable got : boolean;

    procedure tick is
    begin
      wait until rising_edge(clk);
      wait for 1 ns;
    end procedure;

    impure function ctl return std_logic_vector is
    begin
      return run_en & pos_clr & ats_brake & strobe_en;
    end function;

    procedure hold_check(what : string) is
    begin
      assert vw = vw_hold and snd = snd_hold and ctl = ctl_hold
        report "outputs moved without a done (" & what & ") at item " & integer'image(n)
        severity failure;
    end procedure;

    procedure snap is
    begin
      vw_hold := vw;
      snd_hold := snd;
      ctl_hold := ctl;
    end procedure;
  begin
    tick;
    tick;
    rst <= '0';
    tick;
    assert vw = VIEW_ZERO and snd = SND_ZERO and ctl = "0100" and done = '0'
      report "outputs not at their reset values" severity failure;
    snap;
    max_cyc := 0;
    while not endfile(fi) loop
      readline(fi, li);
      next when li'length = 0;
      read(li, tag);
      hold_check("between items");
      if tag = 'I' or tag = 'B' then
        read(li, x); sw <= std_logic_vector(to_unsigned(x, 16));
        read(li, x); btnc <= sl(x);
        read(li, x); btnu <= sl(x);
        read(li, x); p_notch <= to_unsigned(x, 3);
        read(li, x); b_notch <= to_unsigned(x, 4);
        read(li, x); eb_armed <= sl(x);
        read(li, x); eb_dump <= sl(x);
        read(li, x); gap_mask <= std_logic_vector(to_unsigned(x, 16));
        read(li, x); vel <= to_unsigned(x, 26);
        read(li, x); pos_mm <= to_unsigned(x, 24);
        read(li, x); speed_bcd <= to_unsigned(x, 12);
        read(li, x); power_cut <= sl(x);
        read(li, x); frame_ctr <= to_unsigned(x, 8);
        step <= '1';
        tick;                                   -- now in cycle c + 1
        step <= '0';
        cyc := 1;
        dones := 0;
        got := false;
        for k in 1 to PERIOD - 1 loop
          if tag = 'B' and cyc = 3 then
            step <= '1';
          else
            step <= '0';
          end if;
          if done = '1' then
            dones := dones + 1;
            if not got then
              got := true;
              if cyc > max_cyc then max_cyc := cyc; end if;
              write(lo, string'("O ")); write(lo, n);
              write(lo, string'(" ")); write(lo, b2i(run_en));
              write(lo, string'(" ")); write(lo, b2i(pos_clr));
              write(lo, string'(" ")); write(lo, b2i(ats_brake));
              write(lo, string'(" ")); write(lo, b2i(strobe_en));
              for f in 0 to VIEW_FIELDS - 1 loop
                write(lo, string'(" ")); write(lo, to_integer(view_field(vw, f)));
              end loop;
              write(lo, string'(" ")); write(lo, b2i(snd.horn));
              write(lo, string'(" ")); write(lo, b2i(snd.emg_hiss));
              write(lo, string'(" ")); write(lo, b2i(snd.overspeed));
              write(lo, string'(" ")); write(lo, b2i(snd.power_cut));
              write(lo, string'(" ")); write(lo, b2i(snd.gap_blip));
              write(lo, string'(" ")); write(lo, b2i(snd.ok_chirp));
              write(lo, string'(" ")); write(lo, jingle_t'pos(snd.jingle));
              write(lo, string'(" ")); write(lo, b2i(snd.jingle_go));
              write(lo, string'(" ")); write(lo, cyc);
              writeline(fo, lo);
              snap;
            end if;
          elsif got then
            hold_check("after done");
          end if;
          tick;
          cyc := cyc + 1;
        end loop;
        step <= '0';
        assert dones = 1 report "item " & integer'image(n) & ": " & integer'image(dones)
          & " done pulses" severity failure;
        assert max_cyc <= FSM_BUDGET report "over the 4 096-cycle budget" severity failure;
      elsif tag = 'M' then
        for k in 1 to PERIOD loop
          assert done = '0' report "done without a step" severity failure;
          hold_check("missing step");
          tick;
        end loop;
        write(lo, string'("M ")); write(lo, n);
        writeline(fo, lo);
      elsif tag = 'R' then
        rst <= '1';
        tick;
        rst <= '0';
        assert vw = VIEW_ZERO and snd = SND_ZERO and ctl = "0100" and done = '0'
          report "outputs not at their reset values after R" severity failure;
        tick;
        snap;
        write(lo, string'("R ")); write(lo, n);
        writeline(fo, lo);
      else
        assert false report "bad stimulus tag" severity failure;
      end if;
      n := n + 1;
    end loop;
    report "TB_S3_FSM PASS items=" & integer'image(n) & " max_cycles=" & integer'image(max_cyc);
    stop <= true;
    finish;
  end process;
end architecture;
