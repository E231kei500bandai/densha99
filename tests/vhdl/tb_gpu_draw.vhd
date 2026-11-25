-- tb_gpu_draw: a frame's instance list (from the twin) through gpu_draw into gpu_fb
-- (Stage 1b M3). Drafted with generative AI (Claude Opus, Stage 1b coder session);
-- starting point: tests/vhdl/tb_gpu_raster.vhd.
--
-- Clears the buffer, then hands gpu_draw the instances back to back (each start in
-- the cycle after the last one's inst_done). Writes TRACE: one line per setup ("R"
-- culled, "N" no rows, or "A" and the record and constants as 16-digit hex), and
-- DUMP: the buffer as in tb_gpu_raster. Prints "TB_GPU_DRAW PASS n=<instances>
-- instances=.. vertices=.. skip=.. clip=.. setup=.. spans=.. pixels=.. drain=.."
-- (FAIL if a hazard or a stuck unit was seen).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use ieee.std_logic_textio.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity tb_gpu_draw is
  generic (
    VEC    : string;
    DUMP   : string;
    TRACE  : string;
    DITHER : natural := 0;
    FLAT   : boolean := true
  );
end entity;

architecture sim of tb_gpu_draw is
  signal clk  : std_logic := '0';
  signal stop : boolean := false;
  signal rst, clear_start, clear_done, swap : std_logic := '0';
  signal front, front_valid : std_logic;
  signal inst_start, inst_done, cnt_clr : std_logic := '0';
  signal inst : inst_t := INST_ZERO;
  signal counts : phcnts_t;
  signal p_dr_en, dr_en, fw_en : std_logic;
  signal p_dr_addr, dr_addr, fw_addr : faddr_t;
  signal dr_data, fw_depth : depth_t;
  signal fw_colour : c12_t;
  signal sr_en : std_logic := '0';
  signal sr_addr : faddr_t := (others => '0');
  signal sr_data : c12_t;
  signal dump_mode, t_dr_en : std_logic := '0';
  signal t_dr_addr : faddr_t := (others => '0');
  signal su_done, su_rjct, su_norows : std_logic;
  signal su_rec : rrec_t;
  signal su_pc : pconst_t;
begin
  clk <= not clk after 12.5 ns when not stop;

  u_d : entity work.gpu_draw generic map (G_FLAT => FLAT)
    port map (clk => clk, inst_start => inst_start, inst => inst, inst_done => inst_done,
              dither => to_unsigned(DITHER, 2), cnt_clr => cnt_clr, counts => counts,
              dr_en => p_dr_en, dr_addr => p_dr_addr, dr_data => dr_data,
              fw_en => fw_en, fw_addr => fw_addr, fw_colour => fw_colour, fw_depth => fw_depth,
              su_done => su_done, su_rjct => su_rjct, su_norows => su_norows,
              su_rec => su_rec, su_pc => su_pc);
  u_fb : entity work.gpu_fb generic map (G_FLAT => FLAT)
    port map (clk => clk, rst => rst, clear_start => clear_start, clear_done => clear_done,
              swap => swap, front => front, front_valid => front_valid,
              pw_en => fw_en, pw_addr => fw_addr, pw_colour => fw_colour, pw_depth => fw_depth,
              dr_en => dr_en, dr_addr => dr_addr, dr_data => dr_data,
              sr_en => sr_en, sr_addr => sr_addr, sr_data => sr_data);
  dr_en <= t_dr_en when dump_mode = '1' else p_dr_en;
  dr_addr <= t_dr_addr when dump_mode = '1' else p_dr_addr;

  tracer : process (clk)
    file o : text open write_mode is TRACE;
    variable l : line;
    procedure h(v : signed) is
    begin
      write(l, ' ');
      hwrite(l, std_logic_vector(resize(v, 64)));
    end procedure;
    procedure hu(v : unsigned) is
    begin
      h(signed(resize(v, 64)));
    end procedure;
    procedure e(x : edge_t) is
    begin
      h(x.q); hu(x.r); h(x.qs); hu(x.rs); hu(x.d);
    end procedure;
    procedure rs(x : rstart_t) is
    begin
      for k in 0 to 2 loop h(x.e(k)); end loop;
      for k in 0 to 2 loop h(x.s0(k)); end loop;
      for k in 0 to 2 loop h(x.s1(k)); end loop;
    end procedure;
  begin
    if rising_edge(clk) then
      if su_done = '1' then
        if su_rjct = '1' then
          write(l, string'("R"));
        elsif su_norows = '1' then
          write(l, string'("N"));
        else
          write(l, string'("A"));
          hu(su_rec.first); hu(su_rec.mid); hu(su_rec.fin);
          if su_rec.b_right = '1' then hu(to_unsigned(1, 1)); else hu(to_unsigned(0, 1)); end if;
          e(su_rec.l); e(su_rec.s1); e(su_rec.s2);
          rs(su_rec.e1); rs(su_rec.e2);
          for k in 0 to 2 loop h(su_rec.col0(k)); end loop;
          for k in 0 to 2 loop h(su_rec.cstep(k)); end loop;
          for k in 0 to 2 loop h(su_rec.pstep(k)); end loop;
          hu(su_pc.lo_iw); h(su_pc.lo_uw); h(su_pc.lo_vw);
          hu(su_pc.hi_iw); h(su_pc.hi_uw); h(su_pc.hi_vw);
          hu(su_pc.s); hu(su_pc.lod); hu(su_pc.tex); hu(su_pc.shade);
          if su_pc.cut = '1' then hu(to_unsigned(1, 1)); else hu(to_unsigned(0, 1)); end if;
          if su_pc.emit = '1' then hu(to_unsigned(1, 1)); else hu(to_unsigned(0, 1)); end if;
        end if;
        writeline(o, l);
      end if;
    end if;
  end process;

  drive : process
    file f : text open read_mode is VEC;
    file o : text open write_mode is DUMP;
    variable l, ol : line;
    variable m, tx, ty, tz, rel, mir, tone : integer;
    variable n, cyc : natural := 0;
    variable stuck : boolean := false;
  begin
    rst <= '1';
    cnt_clr <= '1';
    wait until rising_edge(clk);
    rst <= '0';
    cnt_clr <= '0';
    clear_start <= '1';
    wait until rising_edge(clk);
    clear_start <= '0';
    loop
      exit when clear_done = '1';
      wait until rising_edge(clk);
    end loop;
    wait until rising_edge(clk);

    while not endfile(f) loop
      readline(f, l);
      read(l, m); read(l, tx); read(l, ty); read(l, tz); read(l, rel); read(l, mir); read(l, tone);
      inst.model <= to_unsigned(m, G_MODEL_ID_BITS);
      inst.tx <= signed(to_unsigned(tx, G_LIST_X_BITS));
      inst.ty <= signed(to_unsigned(ty, G_CAM_Y_BITS));
      inst.tz <= signed(to_unsigned(tz, G_LIST_Z_BITS));
      inst.rel <= to_unsigned(rel, G_YAW_LOG2);
      if mir = 1 then inst.mirror <= '1'; else inst.mirror <= '0'; end if;
      inst.tone <= to_unsigned(tone, 2);
      inst_start <= '1';
      wait until rising_edge(clk);
      inst_start <= '0';
      cyc := 0;
      loop
        wait until rising_edge(clk);
        exit when inst_done = '1';
        cyc := cyc + 1;
        if cyc > 2000000 then stuck := true; exit; end if;
      end loop;
      n := n + 1;
      exit when stuck;
    end loop;

    for i in 1 to 20 loop wait until rising_edge(clk); end loop;
    swap <= '1';
    wait until rising_edge(clk);
    swap <= '0';
    dump_mode <= '1';
    wait until rising_edge(clk);
    for a in 0 to G_BUF_PIXELS + 2 loop
      if a < G_BUF_PIXELS then
        sr_en <= '1'; sr_addr <= to_unsigned(a, 17);
        t_dr_en <= '1'; t_dr_addr <= to_unsigned(a, 17);
      else
        sr_en <= '0'; t_dr_en <= '0';
      end if;
      wait until rising_edge(clk);
      if a >= 3 then
        hwrite(ol, std_logic_vector(sr_data));
        write(ol, ' ');
        hwrite(ol, std_logic_vector(dr_data));
        writeline(o, ol);
      end if;
    end loop;

    write(ol, string'("TB_GPU_DRAW "));
    if stuck then write(ol, string'("FAIL")); else write(ol, string'("PASS")); end if;
    write(ol, string'(" n=") & integer'image(n) &
          " instances=" & integer'image(counts(PH_INST)) &
          " vertices=" & integer'image(counts(PH_VERT)) &
          " skip=" & integer'image(counts(PH_SKIP)) &
          " clip=" & integer'image(counts(PH_CLIP)) &
          " setup=" & integer'image(counts(PH_SETUP)) &
          " spans=" & integer'image(counts(PH_SPAN)) &
          " pixels=" & integer'image(counts(PH_PIX)) &
          " drain=" & integer'image(counts(PH_DRAIN)));
    writeline(output, ol);
    stop <= true;
    wait;
  end process;
end architecture;
