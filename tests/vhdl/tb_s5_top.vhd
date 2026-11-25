-- tb_s5_top: densha_top driven only through its board pins, every output pin recorded
-- for pytest to compare with the twins (tools/densha/top_drive.py).
-- Drafted with generative AI (Claude Opus, Stage 5 coder session). Starting point: none
-- (the VGA capture follows tests/vhdl/tb_render_frame.vhd).
--
-- The clock comes from the stand-in tests/vhdl/sim_clk_wiz_0.vhd. Cycle A (absolute)
-- is the time just after rising edge A of clk_pix (edge 0 is its first); this process
-- acts at A + 5 ns: it reads every output pin for cycle A, then applies the stimulus
-- lines of cycle A, which the next edge samples. Lines with A = -1 are applied before
-- the first edge.
-- STIM lines, sorted by A:
--   E A word   SW = word(15..0), BTNC = word(16), BTNU = word(17)
--   R A lvl    CPU_RESETN
--   L A lvl    sim_lock_hold (1 = the stand-in drops locked)
--   D A k      dump the next whole frame that starts after A to DUMP_PREFIX<k>.rgb12
--   F A        write "Q A n": cycles with LED16_R = '1' since the previous F
--   T A        end after cycle A
-- OUTF lines:
--   S A an seg dp     seven-segment pins after a change (seg = CA..CG as bits 6..0)
--   L A led           LED[15:0] after a change
--   A A h             AUD_PWM after a change (1 = released, reads 'H'; 0 = driven low)
--   V A               VGA_VS fell (start of a vsync pulse)
--   HW A w / VW A w   an HS / VS low pulse ending at A was w cycles (only if not 128 /
--                     4 lines); HP A p: HS falls p cycles apart (only if not H_TOTAL)
--   P k A             dump k's first pixel (row 0, col 0) was in cycle A
--   Z A rgb           rgb /= 0 outside the active area (at most 50 lines)
--   X A / Y A         design reset fell / rose (read-only external name; diagnostic)
--   last: "TB_S5_TOP PASS cycles=<A>"
-- OUTF3D lines (G_3D true; Stage 5b, ruling R73), the engine's control read through
-- VHDL-2008 external names into dut.u_render.gen_3d, sampled with the pins at A + 5 ns:
--   J A          gpu_core job_start ('1' in the tick's cycle that starts a job)
--   JD A         gpu_core job_done (the job's last cycle)
--   W A          gpu_core swap
--   FV A v b     front_valid and gpu_core busy in each frame_tick's cycle
--   RX A b w c   a cycle with the top's rst = '1' (not the first of its run) in which the
--                engine is busy (b), writes a pixel (w) or clears (c): none expected
--                (ruling R71: reset reaches the engine, the draw and the clear)
-- Checked on every cycle (severity failure, named):
--   S5_AUD_HIGH  AUD_PWM is never '1' (driven high) against the 'H' pull-up
--   S5_AUD_SD    AUD_SD = '1'
--   S5_AN_ONEHOT at most one anode low
--   S5_RGBLED    LED16_R = LED17_R, never '1' two cycles running (<= 50 % duty)
--   S5_METAVALUE no output pin is X/U/Z (except AUD_PWM's 'Z') once the clock runs

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use std.env.all;
use work.densha_const_pkg.all;
use work.sim_clk_pkg.all;

entity tb_s5_top is
  generic (
    STIM        : string;
    OUTF        : string;
    DUMP_PREFIX : string;
    -- Stage 5b: the flat build unless a test asks for the 3D picture; the engine's
    -- memories in their one-array simulation form
    G_3D        : boolean := false;
    G_FLAT      : boolean := true;
    -- G_3D only: the engine probe's record (lines below)
    OUTF3D      : string := ""
  );
end entity;

architecture sim of tb_s5_top is
  constant H_BP : natural := H_TOTAL - H_ACTIVE - H_FP - H_SYNC;
  constant V_BP : natural := V_TOTAL - V_ACTIVE - V_FP - V_SYNC;

  signal clk100 : std_logic := '0';
  signal cpu_resetn, btnc, btnu : std_logic := '0';
  signal sw : std_logic_vector(15 downto 0) := (others => '0');
  signal led : std_logic_vector(15 downto 0);
  signal led16_r, led17_r, vga_hs, vga_vs : std_logic;
  signal vga_r, vga_g, vga_b : std_logic_vector(3 downto 0);
  signal ca, cb, cc, cd, ce, cf, cg, dp : std_logic;
  signal an : std_logic_vector(7 downto 0);
  signal aud_pwm, aud_sd : std_logic;
  signal stop : boolean := false;

  function zeros(v : std_logic_vector) return natural is
    variable n : natural := 0;
  begin
    for i in v'range loop
      if v(i) = '0' then n := n + 1; end if;
    end loop;
    return n;
  end function;

  function sl(x : integer) return std_logic is
  begin
    if x = 1 then return '1'; end if;
    return '0';
  end function;

  function sl01(x : std_logic) return integer is
  begin
    if x = '1' then return 1; end if;
    return 0;
  end function;

  function hex3(c : std_logic_vector(11 downto 0)) return string is
    constant HEX : string(1 to 16) := "0123456789ABCDEF";
  begin
    return HEX(to_integer(unsigned(c(11 downto 8))) + 1) & HEX(to_integer(unsigned(c(7 downto 4))) + 1)
           & HEX(to_integer(unsigned(c(3 downto 0))) + 1);
  end function;
begin
  clk100 <= not clk100 after 5 ns when not stop;
  aud_pwm <= 'H';                     -- the board's pull-up on the filter input

  dut : entity work.densha_top
    generic map (G_3D => G_3D, G_FLAT => G_FLAT)
    port map (CLK100MHZ => clk100, CPU_RESETN => cpu_resetn, SW => sw, BTNC => btnc,
              BTNU => btnu, LED => led, LED16_R => led16_r, LED17_R => led17_r,
              VGA_R => vga_r, VGA_G => vga_g, VGA_B => vga_b, VGA_HS => vga_hs,
              VGA_VS => vga_vs, CA => ca, CB => cb, CC => cc, CD => cd, CE => ce, CF => cf,
              CG => cg, DP => dp, AN => an, AUD_PWM => aud_pwm, AUD_SD => aud_sd);

  -- the engine probe (G_3D only: the names exist only in gpu_video's 3D build)
  g_probe : if G_3D generate
    probe : process
      alias tick is << signal .tb_s5_top.dut.frame_tick : std_logic >>;
      alias js is << signal .tb_s5_top.dut.u_render.gen_3d.u_core.job_start : std_logic >>;
      alias jd is << signal .tb_s5_top.dut.u_render.gen_3d.u_core.job_done : std_logic >>;
      alias sw is << signal .tb_s5_top.dut.u_render.gen_3d.u_core.swap : std_logic >>;
      alias fv is << signal .tb_s5_top.dut.u_render.gen_3d.front_valid : std_logic >>;
      alias busy is << signal .tb_s5_top.dut.u_render.gen_3d.u_core.busy : std_logic >>;
      alias pw is << signal .tb_s5_top.dut.u_render.gen_3d.u_core.fw_en : std_logic >>;
      alias clr is << signal .tb_s5_top.dut.u_render.gen_3d.u_core.u_fb.clearing : std_logic >>;
      alias rst is << signal .tb_s5_top.dut.rst : std_logic >>;
      variable rst_prev : std_logic := '0';
      variable nrx : natural := 0;
      file fp : text open write_mode is OUTF3D;
      variable lp : line;
      variable a : integer := -1;
      procedure put(t : string) is
      begin
        write(lp, t); write(lp, string'(" ")); write(lp, a); writeline(fp, lp);
      end procedure;
    begin
      loop
        wait until rising_edge(sim_clk_pix) or stop;
        exit when stop;
        wait for 5 ns;
        a := a + 1;
        if js = '1' then put("J"); end if;
        if jd = '1' then put("JD"); end if;
        if sw = '1' then put("W"); end if;
        if tick = '1' then
          write(lp, string'("FV ")); write(lp, a); write(lp, string'(" "));
          write(lp, sl01(fv)); write(lp, string'(" ")); write(lp, sl01(busy)); writeline(fp, lp);
        end if;
        if rst = '1' and rst_prev = '1' and (busy = '1' or pw = '1' or clr = '1') and nrx < 50 then
          nrx := nrx + 1;
          write(lp, string'("RX ")); write(lp, a); write(lp, string'(" ")); write(lp, sl01(busy));
          write(lp, string'(" ")); write(lp, sl01(pw)); write(lp, string'(" "));
          write(lp, sl01(clr)); writeline(fp, lp);
        end if;
        rst_prev := rst;
      end loop;
      file_close(fp);
      wait;
    end process;
  end generate;

  main : process
    alias rst is << signal .tb_s5_top.dut.rst : std_logic >>;
    file fi : text open read_mode is STIM;
    file fo : text open write_mode is OUTF;
    file fd : text;
    variable li, lo, ld : line;
    variable tag : character;
    variable nt, x, y : integer;
    variable have : boolean := false;
    variable a : integer := -1;
    variable t_end : integer := integer'high;
    -- pin state as last written out
    variable seg_q : std_logic_vector(15 downto 0);
    variable segv : std_logic_vector(6 downto 0);
    variable led_q : std_logic_vector(15 downto 0);
    variable aud_q, rst_q, r16_prev : std_logic;
    variable q_cnt : natural := 0;
    -- VGA capture (from the output sync, as tb_render_frame)
    variable hs_prev, vs_prev : std_logic := '1';
    variable line_n : integer := -1;
    variable hcnt : integer := -1;
    variable hs_fall, vs_fall, hs_fall_prev : integer := -1;
    variable r, c : integer;
    variable rgb : std_logic_vector(11 downto 0);
    variable armed, dumping : boolean := false;
    variable arm_k, npix : natural := 0;
    variable nz : natural := 0;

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

    procedure apply is
    begin
      while have and nt <= a loop
        case tag is
          when 'E' =>
            read(li, x);
            sw <= std_logic_vector(to_unsigned(x mod 65536, 16));
            btnc <= sl((x / 65536) mod 2);
            btnu <= sl((x / 131072) mod 2);
          when 'R' =>
            read(li, x);
            cpu_resetn <= sl(x);
            line_n := -1;                -- the picture restarts: find the sync again
            hs_fall_prev := -1;
          when 'L' =>
            read(li, x);
            sim_lock_hold <= sl(x);
            line_n := -1;
            hs_fall_prev := -1;
          when 'D' =>
            read(li, x);
            armed := true;
            arm_k := x;
          when 'F' =>
            write(lo, string'("Q ")); write(lo, a); write(lo, string'(" ")); write(lo, q_cnt);
            writeline(fo, lo);
            q_cnt := 0;
          when 'T' =>
            t_end := nt;
          when others =>
            report "bad STIM tag " & tag severity failure;
        end case;
        fetch;
      end loop;
    end procedure;

    procedure out2(t : string; v : integer) is
    begin
      write(lo, t); write(lo, string'(" ")); write(lo, a); write(lo, string'(" ")); write(lo, v);
      writeline(fo, lo);
    end procedure;
  begin
    fetch;
    apply;                                   -- the A = -1 lines: pins before the first edge
    seg_q := (others => 'U');
    led_q := (others => 'U');
    aud_q := 'U';
    rst_q := 'U';
    r16_prev := '0';
    loop
      wait until rising_edge(sim_clk_pix);
      wait for 5 ns;
      a := a + 1;

      -- ---------------------------------------------------- per-cycle checks
      assert aud_pwm /= '1' report "S5_AUD_HIGH: AUD_PWM driven high at cycle " & integer'image(a)
        severity failure;
      assert aud_sd = '1' report "S5_AUD_SD: AUD_SD is not '1' at cycle " & integer'image(a)
        severity failure;
      assert zeros(an) <= 1 report "S5_AN_ONEHOT: two anodes low at cycle " & integer'image(a)
        severity failure;
      assert led16_r = led17_r and not (led16_r = '1' and r16_prev = '1')
        report "S5_RGBLED: LED16_R/LED17_R differ or lit two cycles running at cycle "
               & integer'image(a) severity failure;
      assert not (is_x(led) or is_x(std_logic_vector'(vga_r & vga_g & vga_b)) or is_x(an)
                  or is_x(std_logic_vector'(ca & cb & cc & cd & ce & cf & cg & dp & led16_r & vga_hs & vga_vs))
                  or (aud_pwm /= '0' and aud_pwm /= 'H'))
        report "S5_METAVALUE: an output pin is not 0/1 at cycle " & integer'image(a)
        severity failure;
      r16_prev := led16_r;
      if led16_r = '1' then q_cnt := q_cnt + 1; end if;

      -- ---------------------------------------------------- pin changes
      segv := ca & cb & cc & cd & ce & cf & cg;
      if (an & dp & segv) /= seg_q(15 downto 0) then
        seg_q(15 downto 0) := an & dp & segv;
        write(lo, string'("S ")); write(lo, a);
        write(lo, string'(" ")); write(lo, to_integer(unsigned(an)));
        write(lo, string'(" ")); write(lo, to_integer(unsigned(segv)));
        if dp = '1' then write(lo, string'(" 1")); else write(lo, string'(" 0")); end if;
        writeline(fo, lo);
      end if;
      if rst /= rst_q then
        if rst = '0' then write(lo, string'("X ")); else write(lo, string'("Y ")); end if;
        write(lo, a);
        writeline(fo, lo);
        rst_q := rst;
      end if;
      if led /= led_q then
        out2("L", to_integer(unsigned(led)));
        led_q := led;
      end if;
      if to_X01(aud_pwm) /= aud_q then
        aud_q := to_X01(aud_pwm);
        if aud_q = '1' then out2("A", 1); else out2("A", 0); end if;
      end if;

      -- ---------------------------------------------------- VGA capture
      if vs_prev = '1' and vga_vs = '0' then
        write(lo, string'("V ")); write(lo, a); writeline(fo, lo);
        vs_fall := a;
      end if;
      if vs_prev = '0' and vga_vs = '1' then
        line_n := 0;
        if vs_fall >= 0 and a - vs_fall /= V_SYNC * H_TOTAL then
          out2("VW", a - vs_fall);
        end if;
      end if;
      if hs_prev = '1' and vga_hs = '0' then
        if hs_fall_prev >= 0 and a - hs_fall_prev /= H_TOTAL then
          out2("HP", a - hs_fall_prev);
        end if;
        hs_fall_prev := a;
        hs_fall := a;
      end if;
      if hs_prev = '0' and vga_hs = '1' then
        hcnt := 0;
        if line_n >= 0 then
          line_n := line_n + 1;
        end if;
        if hs_fall >= 0 and a - hs_fall /= H_SYNC then
          out2("HW", a - hs_fall);
        end if;
      elsif hcnt >= 0 then
        hcnt := hcnt + 1;
      end if;
      hs_prev := vga_hs;
      vs_prev := vga_vs;

      rgb := vga_r & vga_g & vga_b;
      r := line_n - V_BP;
      c := hcnt - H_BP;
      if line_n >= 0 and r >= 0 and r < V_ACTIVE and hcnt >= 0 and c >= 0 and c < H_ACTIVE then
        if armed and not dumping and r = 0 and c = 0 then
          file_open(fd, DUMP_PREFIX & integer'image(arm_k) & ".rgb12", write_mode);
          dumping := true;
          armed := false;
          npix := 0;
          write(lo, string'("P ")); write(lo, arm_k); write(lo, string'(" ")); write(lo, a);
          writeline(fo, lo);
        end if;
        if dumping then
          write(ld, hex3(rgb));
          writeline(fd, ld);
          npix := npix + 1;
          if npix = H_ACTIVE * V_ACTIVE then
            file_close(fd);
            dumping := false;
          end if;
        end if;
      elsif unsigned(rgb) /= 0 and nz < 50 then
        nz := nz + 1;
        write(lo, string'("Z ")); write(lo, a); write(lo, string'(" ")); write(lo, hex3(rgb));
        writeline(fo, lo);
      end if;

      -- ---------------------------------------------------- stimulus for the next edge
      apply;
      exit when a >= t_end;
    end loop;
    assert not dumping report "simulation ended inside a dumped frame" severity failure;
    write(lo, string'("TB_S5_TOP PASS cycles=")); write(lo, a);
    writeline(fo, lo);
    stop <= true;
    finish;
  end process;

end architecture;
