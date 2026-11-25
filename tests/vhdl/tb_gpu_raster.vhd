-- tb_gpu_raster: the Early Run (Stage 1b M2). The twin's raster records of one frame
-- (tests/vhdl/gpu1b_vec.py record_frame) through gpu_raster, gpu_pixel and gpu_fb;
-- the buffer is dumped for the test to compare with the twin's Buffers.
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Per triangle: load gpu_pixel, wait for ready, start gpu_raster, count the cycles
-- from start to done (both included) against 4 rows + tested + 16 (tested > 0),
-- and the pixels against tested. Every depth read is checked against the reads of
-- the 16 cycles before it (pixels not yet written): the read-write hazard.
-- Prints "TB_GPU_RASTER PASS|FAIL n=<triangles> clear=<cycles> span_pix_drain=<cycles>
-- badcyc=<n> badpix=<n> hazards=<n> other=<words of the undrawn buffer not KEY>
-- first=<...>"; writes DUMP: 84,000 lines
-- "<colour hex> <depth hex>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use ieee.std_logic_textio.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity tb_gpu_raster is
  generic (
    VEC    : string;
    DUMP   : string;
    DITHER : natural := 0;
    FLAT   : boolean := true
  );
end entity;

architecture sim of tb_gpu_raster is
  signal clk  : std_logic := '0';
  signal stop : boolean := false;

  signal rst, clear_start, clear_done, swap : std_logic := '0';
  signal front, front_valid : std_logic;
  signal r_start, r_done : std_logic := '0';
  signal rec : rrec_t := RREC_ZERO;
  signal px_v : std_logic;
  signal px_x : unsigned(8 downto 0);
  signal px_y : row_t;
  signal px_acc : acc3_t;
  signal load, ready : std_logic := '0';
  signal pc : pconst_t := PCONST_ZERO;
  signal p_dr_en, dr_en : std_logic;
  signal p_dr_addr, dr_addr : faddr_t;
  signal dr_data : depth_t;
  signal fw_en : std_logic;
  signal fw_addr : faddr_t;
  signal fw_colour : c12_t;
  signal fw_depth : depth_t;
  signal sr_en : std_logic := '0';
  signal sr_addr : faddr_t := (others => '0');
  signal sr_data : c12_t;
  signal dump_mode : std_logic := '0';
  signal t_dr_en : std_logic := '0';
  signal t_dr_addr : faddr_t := (others => '0');
  signal hazards : natural := 0;
begin
  clk <= not clk after 12.5 ns when not stop;

  u_r : entity work.gpu_raster port map (clk => clk, start => r_start, rec => rec, done => r_done,
                                         px_v => px_v, px_x => px_x, px_y => px_y, px_acc => px_acc);
  u_p : entity work.gpu_pixel generic map (G_FLAT => FLAT)
    port map (clk => clk, load => load, pc_in => pc, ready => ready,
              dither => to_unsigned(DITHER, 2),
              px_v => px_v, px_x => px_x, px_y => px_y, px_acc => px_acc,
              dr_en => p_dr_en, dr_addr => p_dr_addr, dr_data => dr_data,
              fw_en => fw_en, fw_addr => fw_addr, fw_colour => fw_colour, fw_depth => fw_depth);
  u_fb : entity work.gpu_fb generic map (G_FLAT => FLAT)
    port map (clk => clk, rst => rst, clear_start => clear_start, clear_done => clear_done,
              swap => swap, front => front, front_valid => front_valid,
              pw_en => fw_en, pw_addr => fw_addr, pw_colour => fw_colour, pw_depth => fw_depth,
              dr_en => dr_en, dr_addr => dr_addr, dr_data => dr_data,
              sr_en => sr_en, sr_addr => sr_addr, sr_data => sr_data);
  dr_en <= t_dr_en when dump_mode = '1' else p_dr_en;
  dr_addr <= t_dr_addr when dump_mode = '1' else p_dr_addr;

  -- the read-write hazard: a depth read of an address read in the 16 cycles before
  hz : process (clk)
    type h_t is array (1 to 16) of integer;
    variable h : h_t := (others => -1);
  begin
    if rising_edge(clk) then
      if p_dr_en = '1' and dump_mode = '0' then
        for k in 1 to 16 loop
          if h(k) = to_integer(p_dr_addr) then
            hazards <= hazards + 1;
          end if;
        end loop;
      end if;
      for k in 16 downto 2 loop h(k) := h(k - 1); end loop;
      if p_dr_en = '1' then h(1) := to_integer(p_dr_addr); else h(1) := -1; end if;
    end if;
  end process;

  drive : process
    file f : text open read_mode is VEC;
    file o : text open write_mode is DUMP;
    variable l, first, ol : line;
    variable w : std_logic_vector(63 downto 0);
    variable vals : std_logic_vector(64 * 60 - 1 downto 0);
    variable nf : natural;
    variable rr : rrec_t;
    variable pp : pconst_t;
    variable rows, tested, cyc, npix, want : natural;
    variable ntri, badcyc, badpix, total, clear_cyc, other : natural := 0;
    variable vld : std_logic_vector(0 to 2);
    type cbuf_t is array (0 to 2) of natural;
    variable cq : cbuf_t;

    impure function fld(i : natural) return std_logic_vector is
      variable r : std_logic_vector(63 downto 0);
    begin
      r := vals(64 * i + 63 downto 64 * i);
      return r;
    end function;
    impure function fs(i : natural; n : natural) return signed is
    begin
      return resize(signed(fld(i)), n);
    end function;
    impure function fu(i : natural; n : natural) return unsigned is
    begin
      return resize(unsigned(fld(i)), n);
    end function;
    impure function edge(i : natural) return edge_t is
      variable e : edge_t;
    begin
      e.q := fs(i, e.q'length); e.r := fu(i + 1, e.r'length); e.qs := fs(i + 2, e.qs'length);
      e.rs := fu(i + 3, e.rs'length); e.d := fu(i + 4, e.d'length);
      return e;
    end function;
    impure function rs3(i : natural) return rstart_t is
      variable e : rstart_t;
    begin
      for k in 0 to 2 loop
        e.e(k) := fs(i + k, G_ACC_BITS); e.s0(k) := fs(i + 3 + k, G_ACC_BITS);
        e.s1(k) := fs(i + 6 + k, G_ACC_BITS);
      end loop;
      return e;
    end function;
    impure function a3(i : natural) return acc3_t is
      variable a : acc3_t;
    begin
      for k in 0 to 2 loop a(k) := fs(i + k, G_ACC_BITS); end loop;
      return a;
    end function;
  begin
    rst <= '1';
    wait until rising_edge(clk);
    rst <= '0';
    -- the clear
    clear_start <= '1';
    wait until rising_edge(clk);
    clear_start <= '0';
    clear_cyc := 1;
    loop
      -- clear_done is sampled before this edge's update: it was high in the cycle just ended
      exit when clear_done = '1';
      wait until rising_edge(clk);
      clear_cyc := clear_cyc + 1;
    end loop;
    wait until rising_edge(clk);

    while not endfile(f) loop
      readline(f, l);
      nf := 0;
      while nf < 60 loop
        hread(l, w);
        vals(64 * nf + 63 downto 64 * nf) := w;
        nf := nf + 1;
      end loop;
      rr.first := fu(0, 8); rr.mid := fu(1, 8); rr.fin := fu(2, 8);
      rr.b_right := fld(3)(0);
      rr.l := edge(4); rr.s1 := edge(9); rr.s2 := edge(14);
      rr.e1 := rs3(19); rr.e2 := rs3(28);
      rr.col0 := a3(37); rr.cstep := a3(40); rr.pstep := a3(43);
      pp.lo_iw := fu(46, G_IW_BITS); pp.lo_uw := fs(47, G_UW_BITS); pp.lo_vw := fs(48, G_UW_BITS);
      pp.hi_iw := fu(49, G_IW_BITS); pp.hi_uw := fs(50, G_UW_BITS); pp.hi_vw := fs(51, G_UW_BITS);
      pp.s := fu(52, 5); pp.lod := fu(53, 3); pp.tex := fu(54, 6); pp.shade := fu(55, 4);
      pp.cut := fld(56)(0); pp.emit := fld(57)(0);
      rows := to_integer(fu(58, 31)); tested := to_integer(fu(59, 31));
      -- load the pixel unit
      pc <= pp; load <= '1';
      wait until rising_edge(clk);
      load <= '0';
      wait until rising_edge(clk);
      while ready /= '1' loop wait until rising_edge(clk); end loop;
      -- the triangle
      rec <= rr; r_start <= '1';
      wait until rising_edge(clk);
      r_start <= '0';
      cyc := 1; npix := 0;
      loop
        -- signals here are those of the cycle that just ended
        if px_v = '1' then npix := npix + 1; end if;
        exit when r_done = '1';
        wait until rising_edge(clk);
        cyc := cyc + 1;
        assert cyc < 200000 report "raster never finished" severity failure;
      end loop;
      want := 4 * rows + tested;
      if tested > 0 then want := want + 16; end if;
      if cyc /= want or npix /= tested then
        if first = null then
          write(first, string'("first=(tri ") & integer'image(ntri) & " cycles " &
                integer'image(cyc) & " want " & integer'image(want) & " pixels " &
                integer'image(npix) & " want " & integer'image(tested) & ")");
        end if;
      end if;
      if cyc /= want then badcyc := badcyc + 1; end if;
      if npix /= tested then badpix := badpix + 1; end if;
      total := total + cyc;
      ntri := ntri + 1;
    end loop;

    -- dump: swap (the drawn buffer goes front), read colour and depth together
    for i in 1 to 20 loop wait until rising_edge(clk); end loop;
    swap <= '1';
    wait until rising_edge(clk);
    swap <= '0';
    dump_mode <= '1';
    wait until rising_edge(clk);
    vld := "000";
    for a in 0 to G_BUF_PIXELS + 2 loop
      if a < G_BUF_PIXELS then
        sr_en <= '1'; sr_addr <= to_unsigned(a, 17);
        t_dr_en <= '1'; t_dr_addr <= to_unsigned(a, 17);
      else
        sr_en <= '0'; t_dr_en <= '0';
      end if;
      wait until rising_edge(clk);
      -- the view after an edge is the cycle before it: the data of address a - 3
      if a >= 3 then
        hwrite(ol, std_logic_vector(sr_data));
        write(ol, ' ');
        hwrite(ol, std_logic_vector(dr_data));
        writeline(o, ol);
      end if;
    end loop;

    -- swap back: the other buffer was never drawn and must still hold the key
    sr_en <= '0'; t_dr_en <= '0';
    swap <= '1';
    wait until rising_edge(clk);
    swap <= '0';
    for a in 0 to G_BUF_PIXELS + 2 loop
      if a < G_BUF_PIXELS then
        sr_en <= '1'; sr_addr <= to_unsigned(a, 17);
      else
        sr_en <= '0';
      end if;
      wait until rising_edge(clk);
      if a >= 3 and to_integer(sr_data) /= G_KEY then
        other := other + 1;
      end if;
    end loop;

    if first = null then write(first, string'("")); end if;
    write(ol, string'("TB_GPU_RASTER "));
    if badcyc = 0 and badpix = 0 and hazards = 0 and clear_cyc = G_BUF_PIXELS and other = 0 then
      write(ol, string'("PASS"));
    else
      write(ol, string'("FAIL"));
    end if;
    write(ol, string'(" n=") & integer'image(ntri) & " clear=" & integer'image(clear_cyc) &
          " span_pix_drain=" & integer'image(total) & " badcyc=" & integer'image(badcyc) &
          " badpix=" & integer'image(badpix) & " hazards=" & integer'image(hazards) &
          " other=" & integer'image(other) & " " &
          first.all);
    writeline(output, ol);
    stop <= true;
    wait;
  end process;
end architecture;
