-- tb_gpu_units: the 3D engine's units and memories against vectors from the twin
-- (Stage 1b M1, tests/vhdl/test_vhdl_gpu_units.py writes the vector files).
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- MODE  rz     gpu_div_rz, one z a cycle; lat = cycles from the first z to its rz
--       div    gpu_div (generics NB, DB, QB); cyc = cycles from start to done
--       trig   gpu_trig at every angle
--       depth  depth_code (s = 0 and 8), rec_index and the reciprocal ROM, every iw
--       roms   every ROM, both forms, every address, both ports
--       rams   gpu_mem_list and gpu_mem_fb, both forms, CYCLES of random traffic
-- Prints "TB_GPU_UNITS PASS n=<compared> ..." or "TB_GPU_UNITS FAIL n=<errors> first=...".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use std.env.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;
use work.gpu_rom_pkg.all;

entity tb_gpu_units is
  generic (
    MODE   : string;
    VEC    : string;
    NB     : positive := 46;
    DB     : positive := 25;
    QB     : positive := 21;
    CYCLES : positive := 100000
  );
end entity;

architecture sim of tb_gpu_units is
  signal clk  : std_logic := '0';
  signal stop : boolean := false;

  procedure report_result(name : string; ok : boolean; n : natural; extra : string) is
    variable l : line;
  begin
    if ok then
      write(l, string'("TB_GPU_UNITS PASS n=") & integer'image(n) & " " & extra);
    else
      write(l, string'("TB_GPU_UNITS FAIL n=") & integer'image(n) & " " & extra);
    end if;
    writeline(output, l);
  end procedure;

  -- rz
  signal rz_vi, rz_vo : std_logic := '0';
  signal rz_z  : unsigned(G_CAM_Z_BITS - 2 downto 0) := (others => '0');
  signal rz_q  : rz_t;
  -- div
  signal dv_start, dv_done : std_logic := '0';
  signal dv_n : unsigned(NB - 1 downto 0) := (others => '0');
  signal dv_d : unsigned(DB - 1 downto 0) := (others => '1');
  signal dv_q : unsigned(QB - 1 downto 0);
  signal dv_r : unsigned(DB - 1 downto 0);
  -- trig
  signal tr_vi, tr_vo : std_logic := '0';
  signal tr_a : yaw_t := (others => '0');
  signal tr_s, tr_c : trig_t;
  -- rec ROM (depth mode)
  signal rc_re : std_logic := '0';
  signal rc_a  : unsigned(10 downto 0) := (others => '0');
  signal rc_d  : std_logic_vector(17 downto 0);

  function hexs(v : std_logic_vector) return string is
  begin
    return integer'image(to_integer(unsigned(v(v'high downto v'low))));
  end function;
begin
  clk <= not clk after 12.5 ns when not stop;

  -- =================================================================== rz
  g_rz : if MODE = "rz" generate
    dut : entity work.gpu_div_rz port map (clk => clk, v_in => rz_vi, z_in => rz_z,
                                           v_out => rz_vo, rz_out => rz_q);
    drive : process
      file f : text open read_mode is VEC;
      variable l : line;
      variable z, q : integer;
      type qa_t is array (0 to 63) of integer;
      variable want : qa_t;
      variable wi, ri, n, bad, lat, t0, t : natural := 0;
      variable first : line;
      variable started, eof : boolean := false;
    begin
      wait until rising_edge(clk);
      t := 0;
      loop
        -- issue one z this cycle
        if not endfile(f) then
          readline(f, l); read(l, z); read(l, q);
          want(wi mod 64) := q;   -- tb only: queue index
          wi := wi + 1;
          rz_vi <= '1'; rz_z <= to_unsigned(z, rz_z'length);
          if not started then started := true; t0 := t; end if;
        else
          rz_vi <= '0'; eof := true;
        end if;
        wait until rising_edge(clk);
        t := t + 1;
        if rz_vo = '1' then
          if n = 0 then lat := t - t0 - 1; end if;   -- the TB samples before the edge's update
          if to_integer(rz_q) /= want(ri mod 64) then
            if bad = 0 then
              write(first, string'("first=(") & integer'image(ri) & "," &
                    integer'image(want(ri mod 64)) & "," & integer'image(to_integer(rz_q)) & ")");
            end if;
            bad := bad + 1;
          end if;
          ri := ri + 1; n := n + 1;
        end if;
        exit when eof and ri = wi;
        exit when t > wi + 200;
      end loop;
      if first = null then write(first, string'("")); end if;
      report_result("rz", bad = 0 and ri = wi, n, "lat=" & integer'image(lat) & " bad=" &
                    integer'image(bad) & " " & first.all);
      stop <= true; wait;
    end process;
  end generate;

  -- =================================================================== div
  g_div : if MODE = "div" generate
    dut : entity work.gpu_div
      generic map (NB => NB, DB => DB, QB => QB)
      port map (clk => clk, start => dv_start, n => dv_n, d => dv_d, done => dv_done,
                q => dv_q, r => dv_r);
    drive : process
      file f : text open read_mode is VEC;
      variable l, first : line;
      variable nbv, dbv, qbv : integer;
      variable n, d, q, r : integer;
      variable sn : string(1 to 1);
      variable cnt, bad, cyc, c : natural := 0;
      -- numerators reach 46 bits: read as decimal text into an unsigned
      variable nv : unsigned(NB - 1 downto 0);
      variable ch : character;
      variable good : boolean;
      procedure read_big(l : inout line; v : out unsigned) is
        variable acc : unsigned(v'length - 1 downto 0) := (others => '0');
        variable c : character;
        variable got : boolean := false;
      begin
        loop
          exit when l'length = 0;
          read(l, c);
          if c >= '0' and c <= '9' then
            acc := resize(acc * 10, acc'length) + (character'pos(c) - character'pos('0'));
            got := true;
          elsif got then
            exit;
          end if;
        end loop;
        v := acc;
      end procedure;
      variable qv : unsigned(QB - 1 downto 0);
      variable rv, dv : unsigned(DB - 1 downto 0);
    begin
      readline(f, l); read(l, nbv); read(l, dbv); read(l, qbv);
      assert nbv = NB and dbv = DB and qbv = QB report "vector shape" severity failure;
      while not endfile(f) loop
        readline(f, l);
        read_big(l, nv); read_big(l, dv); read_big(l, qv); read_big(l, rv);
        wait until rising_edge(clk);
        dv_n <= nv; dv_d <= dv; dv_start <= '1';
        wait until rising_edge(clk);
        dv_start <= '0';
        c := 1;
        while dv_done /= '1' loop
          wait until rising_edge(clk);
          c := c + 1;
          assert c < 200 report "divider never finished" severity failure;
        end loop;
        cyc := c - 1;   -- the TB samples before the edge's update
        if dv_q /= qv or dv_r /= rv then
          if bad = 0 then
            write(first, string'("first=(") & integer'image(cnt) & ")");
          end if;
          bad := bad + 1;
        end if;
        cnt := cnt + 1;
      end loop;
      if first = null then write(first, string'("")); end if;
      report_result("div", bad = 0, cnt, "cyc=" & integer'image(cyc) & " bad=" &
                    integer'image(bad) & " " & first.all);
      stop <= true; wait;
    end process;
  end generate;

  -- =================================================================== trig
  g_trig : if MODE = "trig" generate
    dut : entity work.gpu_trig port map (clk => clk, v_in => tr_vi, a => tr_a, v_out => tr_vo,
                                         sin => tr_s, cos => tr_c);
    drive : process
      file f : text open read_mode is VEC;
      variable l, first : line;
      variable a, s, c : integer;
      type q_t is array (0 to 15) of integer;
      variable ws, wc : q_t;
      variable wi, ri, bad : natural := 0;
      variable eof : boolean := false;
    begin
      wait until rising_edge(clk);
      loop
        if not endfile(f) then
          readline(f, l); read(l, a); read(l, s); read(l, c);
          ws(wi mod 16) := s; wc(wi mod 16) := c; wi := wi + 1;
          tr_vi <= '1'; tr_a <= to_unsigned(a, tr_a'length);
        else
          tr_vi <= '0'; eof := true;
        end if;
        wait until rising_edge(clk);
        if tr_vo = '1' then
          if to_integer(tr_s) /= ws(ri mod 16) or to_integer(tr_c) /= wc(ri mod 16) then
            if bad = 0 then
              write(first, string'("first=(") & integer'image(ri) & ")");
            end if;
            bad := bad + 1;
          end if;
          ri := ri + 1;
        end if;
        exit when eof and ri = wi;
      end loop;
      if first = null then write(first, string'("")); end if;
      report_result("trig", bad = 0, ri, "bad=" & integer'image(bad) & " " & first.all);
      stop <= true; wait;
    end process;
  end generate;

  -- =================================================================== depth
  g_depth : if MODE = "depth" generate
    rom : entity work.gpu_mem_rec generic map (G_FLAT => true)
      port map (clk => clk, re0 => rc_re, ra0 => rc_a, rd0 => rc_d);
    drive : process
      file f : text open read_mode is VEC;
      variable l, first : line;
      variable iw, c0, c8, rec, e : integer;
      variable idx : unsigned(10 downto 0);
      variable ee : natural;
      type q_t is array (0 to 7) of integer;
      variable wr : q_t;
      variable wi, ri, bad : natural := 0;
      variable vld : std_logic_vector(0 to 2) := "000";
      variable eof : boolean := false;
      variable iwv : iw_t;
    begin
      wait until rising_edge(clk);
      loop
        rc_re <= '0';
        if not endfile(f) then
          readline(f, l); read(l, iw); read(l, c0); read(l, c8); read(l, rec); read(l, e);
          iwv := to_unsigned(iw, G_IW_BITS);
          rec_index(iwv, idx, ee);
          if to_integer(depth_code(iwv, 0)) /= c0 or to_integer(depth_code(iwv, 8)) /= c8 or
             ee /= e then
            if bad = 0 then
              write(first, string'("first=(iw ") & integer'image(iw) & ")");
            end if;
            bad := bad + 1;
          end if;
          rc_re <= '1'; rc_a <= idx; wr(wi mod 8) := rec; wi := wi + 1;
        else
          eof := true;
        end if;
        wait until rising_edge(clk);
        if vld(2) = '1' then
          if to_integer(unsigned(rc_d)) /= wr(ri mod 8) then
            if bad = 0 then
              write(first, string'("first=(rec ") & integer'image(ri) & ")");
            end if;
            bad := bad + 1;
          end if;
          ri := ri + 1;
        end if;
        vld := rc_re & vld(0 to 1);
        exit when eof and ri = wi;
      end loop;
      if first = null then write(first, string'("")); end if;
      report_result("depth", bad = 0, wi, "bad=" & integer'image(bad) & " " & first.all);
      stop <= true; wait;
    end process;
  end generate;

  -- =================================================================== roms
  g_roms : if MODE = "roms" generate
    constant NROM : natural := 12;
    type dep_t is array (0 to NROM - 1) of natural;
    constant DEP : dep_t := (ROM_TEXE_DEPTH, ROM_TEXO_DEPTH, ROM_PAL_DEPTH, ROM_MVERT_DEPTH,
                             ROM_MTRI_DEPTH, ROM_LS_DEPTH, ROM_CL_DEPTH, ROM_SINE_DEPTH,
                             ROM_REC_DEPTH, ROM_HILL_DEPTH, ROM_NUM_DEPTH, ROM_BFONT_DEPTH);
    constant WID : dep_t := (ROM_TEXE_WIDTH, ROM_TEXO_WIDTH, ROM_PAL_WIDTH, ROM_MVERT_WIDTH,
                             ROM_MTRI_WIDTH, ROM_LS_WIDTH, ROM_CL_WIDTH, ROM_SINE_WIDTH,
                             ROM_REC_WIDTH, ROM_HILL_WIDTH, ROM_NUM_WIDTH, ROM_BFONT_WIDTH);
    subtype w90_t is std_logic_vector(89 downto 0);
    type out_t is array (0 to NROM - 1) of w90_t;
    signal re : std_logic := '0';
    signal a, a1 : unsigned(15 downto 0) := (others => '0');
    signal fo0, fo1, bo0, bo1 : out_t := (others => (others => '0'));
    signal sel : natural range 0 to NROM - 1 := 0;
  begin
    -- each ROM in both forms; two-port ROMs read port 1 at its own address (a1: the
    -- vector's second address), so a port wired to the other port's address fails
    g_inst : for f in 0 to 1 generate
      constant FLAT : boolean := f = 1;
      signal d0, d1 : out_t := (others => (others => '0'));
      signal r : std_logic_vector(0 to NROM - 1);
    begin
      g_r : for k in 0 to NROM - 1 generate
        r(k) <= re when sel = k else '0';
      end generate;
      m0  : entity work.gpu_mem_texe generic map (FLAT) port map (clk, r(0), a(ubits(DEP(0) - 1) - 1 downto 0), d0(0)(WID(0) - 1 downto 0), r(0), a1(ubits(DEP(0) - 1) - 1 downto 0), d1(0)(WID(0) - 1 downto 0));
      m1  : entity work.gpu_mem_texo generic map (FLAT) port map (clk, r(1), a(ubits(DEP(1) - 1) - 1 downto 0), d0(1)(WID(1) - 1 downto 0), r(1), a1(ubits(DEP(1) - 1) - 1 downto 0), d1(1)(WID(1) - 1 downto 0));
      m2  : entity work.gpu_mem_pal  generic map (FLAT) port map (clk, r(2), a(ubits(DEP(2) - 1) - 1 downto 0), d0(2)(WID(2) - 1 downto 0), r(2), a1(ubits(DEP(2) - 1) - 1 downto 0), d1(2)(WID(2) - 1 downto 0));
      m3  : entity work.gpu_mem_mvert generic map (FLAT) port map (clk, r(3), a(ubits(DEP(3) - 1) - 1 downto 0), d0(3)(WID(3) - 1 downto 0));
      m4  : entity work.gpu_mem_mtri generic map (FLAT) port map (clk, r(4), a(ubits(DEP(4) - 1) - 1 downto 0), d0(4)(WID(4) - 1 downto 0));
      m5  : entity work.gpu_mem_ls   generic map (FLAT) port map (clk, r(5), a(ubits(DEP(5) - 1) - 1 downto 0), d0(5)(WID(5) - 1 downto 0));
      m6  : entity work.gpu_mem_cl   generic map (FLAT) port map (clk, r(6), a(ubits(DEP(6) - 1) - 1 downto 0), d0(6)(WID(6) - 1 downto 0));
      m7  : entity work.gpu_mem_sine generic map (FLAT) port map (clk, r(7), a(ubits(DEP(7) - 1) - 1 downto 0), d0(7)(WID(7) - 1 downto 0), r(7), a1(ubits(DEP(7) - 1) - 1 downto 0), d1(7)(WID(7) - 1 downto 0));
      m8  : entity work.gpu_mem_rec  generic map (FLAT) port map (clk, r(8), a(ubits(DEP(8) - 1) - 1 downto 0), d0(8)(WID(8) - 1 downto 0));
      m9  : entity work.gpu_mem_hill generic map (FLAT) port map (clk, r(9), a(ubits(DEP(9) - 1) - 1 downto 0), d0(9)(WID(9) - 1 downto 0));
      m10 : entity work.gpu_mem_num  generic map (FLAT) port map (clk, r(10), a(ubits(DEP(10) - 1) - 1 downto 0), d0(10)(WID(10) - 1 downto 0), r(10), a1(ubits(DEP(10) - 1) - 1 downto 0), d1(10)(WID(10) - 1 downto 0));
      m11 : entity work.gpu_mem_bfont generic map (FLAT) port map (clk, r(11), a(ubits(DEP(11) - 1) - 1 downto 0), d0(11)(WID(11) - 1 downto 0));
      g_f : if FLAT generate
        fo0 <= d0; fo1 <= d1;
      end generate;
      g_b : if not FLAT generate
        bo0 <= d0; bo1 <= d1;
      end generate;
    end generate;

    drive : process
      file f : text open read_mode is VEC;
      variable l, first : line;
      variable k, ad, c0, c1, c2, ad1, e0, e1, e2 : integer;
      type rec_t is record k : natural; w, w1 : w90_t; end record;
      type q_t is array (0 to 7) of rec_t;
      variable q : q_t;
      variable wi, ri, bad : natural := 0;
      variable vld : std_logic_vector(0 to 2) := "000";
      variable eof : boolean := false;
      variable w, w1 : w90_t;
      variable twoport : boolean;
      variable cur : natural := 0;
    begin
      wait until rising_edge(clk);
      loop
        re <= '0';
        if not endfile(f) then
          readline(f, l); read(l, k); read(l, ad); read(l, c0); read(l, c1); read(l, c2);
          read(l, ad1); read(l, e0); read(l, e1); read(l, e2);
          if k /= cur then
            -- drain the pipeline before switching ROMs
            re <= '0';
            for i in 1 to 4 loop
              wait until rising_edge(clk);
              if vld(2) = '1' then
                ri := ri + 1;
                w := q(ri mod 8).w;
                if fo0(q(ri mod 8).k) /= w or bo0(q(ri mod 8).k) /= w then bad := bad + 1; end if;
              end if;
              vld := '0' & vld(0 to 1);
            end loop;
            cur := k;
          end if;
          w := std_logic_vector(to_unsigned(c2, 30) & to_unsigned(c1, 30) & to_unsigned(c0, 30));
          w1 := std_logic_vector(to_unsigned(e2, 30) & to_unsigned(e1, 30) & to_unsigned(e0, 30));
          sel <= k; a <= to_unsigned(ad, 16); a1 <= to_unsigned(ad1, 16); re <= '1';
          q((wi + 1) mod 8) := (k, w, w1); wi := wi + 1;
        else
          eof := true;
        end if;
        wait until rising_edge(clk);
        if vld(2) = '1' then
          ri := ri + 1;
          w := q(ri mod 8).w;
          w1 := q(ri mod 8).w1;
          twoport := q(ri mod 8).k = 0 or q(ri mod 8).k = 1 or q(ri mod 8).k = 2 or
                     q(ri mod 8).k = 7 or q(ri mod 8).k = 10;
          if fo0(q(ri mod 8).k) /= w or bo0(q(ri mod 8).k) /= w or
             (twoport and (fo1(q(ri mod 8).k) /= w1 or bo1(q(ri mod 8).k) /= w1)) then
            if bad = 0 then
              write(first, string'("first=(rom ") & integer'image(q(ri mod 8).k) & " word " &
                    integer'image(ri) & ")");
            end if;
            bad := bad + 1;
          end if;
        end if;
        vld := re & vld(0 to 1);
        exit when eof and ri = wi;
      end loop;
      if first = null then write(first, string'("")); end if;
      report_result("roms", bad = 0, ri, "bad=" & integer'image(bad) & " " & first.all);
      stop <= true; wait;
    end process;
  end generate;

  -- =================================================================== rams
  g_rams : if MODE = "rams" generate
    signal we, re : std_logic := '0';
    signal wa, ra : unsigned(16 downto 0) := (others => '0');
    signal wd : std_logic_vector(88 downto 0) := (others => '0');
    signal lf0, lb0 : std_logic_vector(88 downto 0);
    signal ff0, fb0 : std_logic_vector(11 downto 0);
  begin
    lf : entity work.gpu_mem_list generic map (true)
      port map (clk, we, wa(8 downto 0), wd, re, ra(8 downto 0), lf0);
    lb : entity work.gpu_mem_list generic map (false)
      port map (clk, we, wa(8 downto 0), wd, re, ra(8 downto 0), lb0);
    ff : entity work.gpu_mem_fb generic map (true)
      port map (clk, we, wa, wd(11 downto 0), re, ra, ff0);
    fbk : entity work.gpu_mem_fb generic map (false)
      port map (clk, we, wa, wd(11 downto 0), re, ra, fb0);

    drive : process
      variable s : unsigned(31 downto 0) := x"1234ABCD";
      variable vld : std_logic_vector(0 to 2) := "000";
      variable n, bad : natural := 0;
      procedure step is
      begin
        s := s(30 downto 0) & (s(31) xor s(21) xor s(1) xor s(0));
      end procedure;
      variable x : natural;
    begin
      for c in 1 to CYCLES loop
        for i in 1 to 7 loop step; end loop;
        we <= s(3);
        re <= s(5) or s(9);
        -- addresses bunched so writes are read back: low half of the buffer mostly
        x := to_integer(s(16 downto 0));
        if x > 83999 then x := x - 50000; end if;
        wa <= to_unsigned(x, 17);
        for i in 1 to 5 loop step; end loop;
        x := to_integer(s(16 downto 0));
        if x > 83999 then x := x - 50000; end if;
        if s(20) = '1' then ra <= wa; else ra <= to_unsigned(x, 17); end if;
        wd <= std_logic_vector(s & s & s(24 downto 0));
        wait until rising_edge(clk);
        if vld(2) = '1' then
          n := n + 1;
          if lf0 /= lb0 or ff0 /= fb0 then bad := bad + 1; end if;
        end if;
        vld := re & vld(0 to 1);
      end loop;
      report_result("rams", bad = 0, n, "bad=" & integer'image(bad));
      stop <= true; wait;
    end process;
  end generate;

end architecture;
