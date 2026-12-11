-- gpu_hud_stamp: the stamp face's runs (face Z: the banner's word, the page titles,
-- the rank letter, the station's name on the doors), 1-bit ink with its outline
-- and shadow derived at scan-out (design sections 22.2 and 22.8, ruling R119; the
-- twin's hudhw.z_ink_line, zrun_slots and stamp_line).
--
-- Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: none.
--
-- Equals hudhw.stamp_line (hud2.stamp_row) for every stamp run, as the per-pixel
-- choice it makes: ink (the run's fill), outline or shadow (black), or the pixel
-- under it; and hudhw.z_ink_clocks' cycle count a line.
--
-- Boundary: start (one cycle, once the frame tables are written) in, then the
-- frame's z runs (zr_ra/zr_rd: run RAM rows LIST_BASE(3) .. + n_z - 1) and z cells
-- (z_ra/z_rd), the look-ahead beam; out, HUD_FACE_LAT - HUD_BASE_LAT + ... = the
-- face's stage-12 time (la + 17): for each of the two windows its ink and black
-- bits (clipped) and the row's fill, and which window applies first.
--   frame setup (from start, about 16 cycles): the runs into registers, their rows
--     [y - 6, y + 42 v + 6), each run given a window by hudhw.zrun_slots' rule (by
--     first row, the first window free 6 rows before it).
--   the ink rasteriser (one, for both windows), during beam row y: the ink of row
--     y + 4 into its window's ring row: each run that has ink there, each cell, its
--     17 two-texel words from the Z ROM, each 1 written as a bit (1 or 2 px a texel:
--     hscale) into eight lanes of 100 x 1 LUT RAM, one lane a pixel: 10 cycles (its start, five
--     run tests, a 4-cycle drain) + per run on the row 1 + per cell 2 + 17 a glyph.
--   the window (two), per pixel: the ink rows y - 3 .. y + 3 read at the column
--     (row y - 3 cleared as it is read for the last time), the outline of the column
--     3 back by the element's OR, written to the outline ring and with the outline
--     rows y - 1 .. y - 3 read k columns further back the shadow, the slit between
--     two outlines closed one column further back: 4 columns behind the read, 8
--     cycles, then held to the face's stage.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.gpu_hud_pkg.all;
use work.gpu_hud_const_pkg.all;

entity gpu_hud_stamp is
  generic (G_FLAT : boolean := false);
  port (
    clk      : in  std_logic;
    rst      : in  std_logic;
    start    : in  std_logic;
    n_z      : in  unsigned(5 downto 0);
    zr_ra    : out unsigned(5 downto 0) := (others => '0');
    zr_rd    : in  std_logic_vector(RROW_W - 1 downto 0);
    z_ra     : out unsigned(5 downto 0) := (others => '0');
    z_rd     : in  std_logic_vector(CELL_W - 1 downto 0);
    la_col   : in  unsigned(10 downto 0);
    la_row   : in  unsigned(9 downto 0);
    z_ink    : out std_logic_vector(0 to 1);
    z_blk    : out std_logic_vector(0 to 1);
    z_fill0  : out unsigned(11 downto 0);
    z_fill1  : out unsigned(11 downto 0);
    z_swap   : out std_logic;                    -- window 1's run before window 0's
    zk_clocks : out unsigned(10 downto 0);       -- the last line's ink rasteriser cycles
    overrun  : out std_logic                     -- sticky: the rasteriser ran past its line
  );
end entity;

architecture rtl of gpu_hud_stamp is
  constant ZF : natural := 5;                    -- face Z in hudpack.FACE_IDS
  constant ZROWS : natural := HF_ROWS(ZF);
  constant ZWPR : natural := HF_WPR(ZF);
  constant ZLO : natural := 6;                   -- window rows above a run's ink (Z_R + shadow)
  constant ZB : natural := LIST_BASE(3);
  constant OUT_LAT : natural := HUD_BASE_LAT + 12;   -- the face's stamp stage
  constant OWN_LAT : natural := 8;

  -- the ink ring's row d rows from ring row p (mod 8 by the width)
  function ring(p : unsigned(2 downto 0); d : integer) return natural is
  begin
    if d < 0 then return to_integer(p - to_unsigned(-d, 3)); end if;
    return to_integer(p + to_unsigned(d, 3));
  end function;

  -- one 100 x 1 lane of a ring: an array of 1-bit words, distributed RAM (RAM128X1S)
  type lane_t is array (0 to 99) of std_logic_vector(0 downto 0);
  attribute ram_style : string;
  type zrun_t is record
    ok, v2, h2, clip : std_logic;
    y : signed(11 downto 0);
    y0, y1 : signed(12 downto 0);                -- the window's rows [y0, y1)
    c0 : unsigned(5 downto 0);
    n : unsigned(5 downto 0);
    fb : natural range 0 to 2047;
    cx0, cx1 : unsigned(9 downto 0);
    cy0, cy1 : signed(11 downto 0);
    win : natural range 0 to 1;
    done : std_logic;                            -- given a window (frame setup)
  end record;
  constant ZRUN0 : zrun_t := (ok | v2 | h2 | clip | done => '0', y | cy0 | cy1 => (others => '0'),
                              y0 | y1 => (others => '0'), c0 | n => (others => '0'), fb => 0,
                              cx0 | cx1 => (others => '0'), win => 0);
  type zruns_t is array (0 to 3) of zrun_t;
  signal runs : zruns_t := (others => ZRUN0);

  -- frame setup
  type fs_t is (F_IDLE, F_READ, F_PICK);
  signal fs : fs_t := F_IDLE;
  signal fi : natural range 0 to 7 := 0;
  type free_t is array (0 to 1) of signed(12 downto 0);
  signal free : free_t := (others => (others => '0'));

  -- the beam
  signal px_x : unsigned(10 downto 0) := (others => '0');
  signal px_y : unsigned(9 downto 0) := (others => '0');
  signal ptr : unsigned(2 downto 0) := (others => '0');          -- the ink ring's row of px_y
  signal optr : unsigned(1 downto 0) := (others => '0');         -- the outline ring's row of px_y

  -- the ink rasteriser
  type rs_t is (R_IDLE, R_RUN, R_CRD, R_CC, R_W, R_DRAIN);
  signal rs : rs_t := R_IDLE;
  signal ri : natural range 0 to 4 := 0;
  signal rj : unsigned(5 downto 0) := (others => '0');
  signal rw : natural range 0 to 31 := 0;
  signal rd_t : natural range 0 to 7 := 0;
  signal r_t : signed(11 downto 0) := (others => '0');            -- the target row
  signal r_k : natural range 0 to 63 := 0;
  signal r_slot : unsigned(2 downto 0) := (others => '0');
  signal r_xs : signed(12 downto 0) := (others => '0');
  signal r_base : unsigned(14 downto 0) := (others => '0');
  signal r_clk, zk_last : unsigned(10 downto 0) := (others => '0');
  signal ovr : std_logic := '0';
  signal f_ra : unsigned(14 downto 0) := (others => '0');
  signal f_rd : std_logic_vector(1 downto 0);
  type side_t is record
    v : std_logic;
    pos : signed(12 downto 0);
    h2 : std_logic;
    win : natural range 0 to 1;
  end record;
  constant SIDE0 : side_t := (v => '0', pos => (others => '0'), h2 => '0', win => 0);
  type sidea_t is array (1 to 3) of side_t;
  signal sp : sidea_t := (others => SIDE0);
  signal sp0 : side_t := SIDE0;

  -- the rings' write ports from the rasteriser (by window, lane)
  type wlane_t is array (0 to 1, 0 to 7) of std_logic;
  type alane_t is array (0 to 1, 0 to 7) of unsigned(6 downto 0);
  signal iw_we : wlane_t := (others => (others => '0'));
  signal iw_a : alane_t := (others => (others => (others => '0')));
  signal iw_slot : unsigned(2 downto 0) := (others => '0');

  -- the window side's reads
  type rdi_t is array (0 to 1, 0 to 7) of std_logic;             -- ink: by window, ring row
  type rdo_t is array (0 to 1, 0 to 3) of std_logic;             -- outline: by window, ring row
  signal ink_rd : rdi_t;
  signal out_rd : rdo_t;
  type oaddr_t is array (0 to 3) of signed(12 downto 0);
  signal ocol : oaddr_t := (others => (others => '0'));                                         -- each outline ring row's column
  signal x1, x2 : unsigned(10 downto 0) := (others => '0');
  type sr_t is array (0 to 1, -3 to 3) of std_logic_vector(0 to 6);
  signal isr : sr_t := (others => (others => (others => '0')));
  type w3_t is array (0 to 1) of std_logic_vector(0 to 2);
  signal blk_sr, ink_sr : w3_t := (others => (others => '0'));
  signal owr : std_logic_vector(0 to 1);                         -- the outline written at x1 - 3
  signal bk : std_logic_vector(0 to 1);                          -- the black (outline or shadow) at x1 - 3

  -- the rows' state (line setup for the next row, committed at the row's start)
  type rowst_t is record
    act : std_logic;
    idx : natural range 0 to 3;
    fill : unsigned(11 downto 0);
    rowoff : std_logic;                          -- the run's clip excludes the row
    clip : std_logic;
    cx0, cx1 : unsigned(9 downto 0);
  end record;
  constant ROWST0 : rowst_t := (act | rowoff | clip => '0', idx => 0, fill => (others => '0'),
                                cx0 | cx1 => (others => '0'));
  type rowsts_t is array (0 to 1) of rowst_t;
  signal nrow, crow : rowsts_t := (others => ROWST0);
  signal n_swap, c_swap : std_logic := '0';
  type nfi_t is array (0 to 1) of natural range 0 to 2047;
  signal nfi : nfi_t := (others => 0);

  -- the outputs and their delay to OUT_LAT
  type o_t is record
    ink, blk : std_logic_vector(0 to 1);
    swap : std_logic;
  end record;
  constant O0 : o_t := (ink | blk => "00", swap => '0');
  type od_t is array (0 to OUT_LAT - OWN_LAT) of o_t;
  signal od : od_t := (others => O0);
  type fd_t is array (0 to OUT_LAT - OWN_LAT) of unsigned(23 downto 0);
  signal fd : fd_t := (others => (others => '0'));

begin
  assert HF_CELL(ZF) = 34 and ZWPR = 17 and ZROWS = 42 and HF_KIND(ZF) = 3
    report "gpu_hud_stamp: face Z's layout" severity failure;
  assert OUT_LAT > OWN_LAT report "gpu_hud_stamp: the stamp's latency" severity failure;

  u_z : entity work.gpu_mem_hud_z generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => '1', ra0 => f_ra, rd0 => f_rd);

  zk_clocks <= zk_last;
  overrun <= ovr;

  -- ================================================================ frame setup
  frame : process (clk)
    variable r : rrow_t;
    variable best : integer;
    variable by : signed(12 downto 0);
    variable h : signed(12 downto 0);
  begin
    if rising_edge(clk) then
      case fs is
        when F_IDLE =>
          if start = '1' then
            fi <= 0;
            zr_ra <= to_unsigned(ZB, 6);
            fs <= F_READ;
          end if;
        when F_READ =>
          -- run row fi on zr_rd (zr_ra set the cycle before)
          r := unpack(zr_rd);
          runs(fi).ok <= '1' when fi < n_z else '0';
          runs(fi).y <= signed(r.y);
          runs(fi).v2 <= r.vs2;
          runs(fi).h2 <= r.hs2;
          runs(fi).c0 <= r.c0(5 downto 0);
          runs(fi).n <= r.n;
          runs(fi).fb <= FILL_BASE(to_integer(r.fill));
          runs(fi).clip <= r.clip;
          runs(fi).cx0 <= r.cx0;
          runs(fi).cx1 <= r.cx1;
          runs(fi).cy0 <= r.cy0;
          runs(fi).cy1 <= r.cy1;
          runs(fi).done <= '1' when fi >= n_z else '0';
          if r.vs2 = '1' then h := to_signed(2 * ZROWS, 13); else h := to_signed(ZROWS, 13); end if;
          runs(fi).y0 <= resize(signed(r.y), 13) - ZLO;
          runs(fi).y1 <= resize(signed(r.y), 13) + h + ZLO;
          if fi = 3 then
            fi <= 0;
            free <= (others => to_signed(-4000, 13));
            fs <= F_PICK;
          else
            fi <= fi + 1;
            zr_ra <= to_unsigned(ZB + fi + 1, 6);
          end if;
        when F_PICK =>
          -- hudhw.zrun_slots: the unplaced run with the first row (the lower index on a
          -- tie) goes to the first window free Z_LO rows before it
          best := -1;
          by := (others => '0');
          for i in 0 to 3 loop
            if runs(i).done = '0' and (best < 0 or runs(i).y0 < by) then
              best := i;
              by := runs(i).y0;
            end if;
          end loop;
          if best < 0 then
            fs <= F_IDLE;
          else
            runs(best).done <= '1';
            if free(0) + ZLO <= runs(best).y0 then
              runs(best).win <= 0;
              free(0) <= runs(best).y1;
            elsif free(1) + ZLO <= runs(best).y0 then
              runs(best).win <= 1;
              free(1) <= runs(best).y1;
            else
              assert false report "gpu_hud_stamp: more stamp runs on a row than windows" severity failure;
            end if;
          end if;
      end case;
      if rst = '1' then
        fs <= F_IDLE;
        for i in 0 to 3 loop runs(i).ok <= '0'; end loop;
      end if;
    end if;
  end process;

  -- ================================================================ the beam, the rows' state
  beam : process (clk)
    variable ny : integer;
    variable k : signed(12 downto 0);
    variable kk : natural range 0 to 63;
    variable st : rowst_t;
    variable idx : integer;
  begin
    if rising_edge(clk) then
      px_x <= la_col;
      px_y <= la_row;
      x1 <= px_x;
      x2 <= x1;
      if la_col = 0 then
        ptr <= ptr + 1;
        optr <= optr + 1;
      end if;
      -- line setup at la_col = H_ACTIVE + 64 (the window side's last column, 803, is
      -- past): for the next row, each window's run, its fill row, its clip
      if la_col = H_ACTIVE + 64 then
        if la_row = V_TOTAL - 1 then ny := 0; else ny := to_integer(la_row) + 1; end if;
        for w in 0 to 1 loop
          st := ROWST0;
          for i in 0 to 3 loop
            if runs(i).ok = '1' and runs(i).win = w and ny >= runs(i).y0 and ny < runs(i).y1 then
              st.act := '1';
              st.idx := i;
              k := to_signed(ny, 13) - resize(runs(i).y, 13);
              if runs(i).v2 = '1' then k := shift_right(k, 1); end if;
              if k < 0 then kk := 0; elsif k > ZROWS - 1 then kk := ZROWS - 1; else kk := to_integer(k); end if;
              nfi(w) <= runs(i).fb + kk;
              st.clip := runs(i).clip;
              st.cx0 := runs(i).cx0;
              st.cx1 := runs(i).cx1;
              if runs(i).clip = '1' and not (ny >= runs(i).cy0 and ny < runs(i).cy1) then
                st.rowoff := '1';
              end if;
            end if;
          end loop;
          nrow(w) <= st;
        end loop;
      end if;
      if la_col = H_ACTIVE + 65 then
        for w in 0 to 1 loop
          nrow(w).fill <= to_unsigned(FILL_ROM(nfi(w)), 12);
        end loop;
        n_swap <= '1' when nrow(0).act = '1' and nrow(1).act = '1' and nrow(1).idx < nrow(0).idx else '0';
      end if;
      if la_col = H_TOTAL - 1 then
        crow <= nrow;
        c_swap <= n_swap;
      end if;
    end if;
  end process;

  -- ================================================================ the ink rasteriser
  rast : process (clk)
    variable r : zrun_t;
    variable t, rr : signed(12 downto 0);
    variable code : natural range 0 to 63;
    variable slot : integer;
    variable cx : signed(12 downto 0);
    variable p : signed(12 downto 0);
    variable s : side_t;
    variable hs : natural range 1 to 2;
    variable bitv : std_logic;
  begin
    if rising_edge(clk) then
      sp0 <= SIDE0;
      case rs is
        when R_IDLE =>
          null;
        when R_RUN =>
          r_clk <= r_clk + 1;
          if ri = 4 then
            rs <= R_DRAIN;
            rd_t <= 0;
          else
            r := runs(ri);
            rr := resize(r_t, 13) - resize(r.y, 13);
            if r.v2 = '1' then
              t := to_signed(2 * ZROWS, 13);
            else
              t := to_signed(ZROWS, 13);
            end if;
            if r.ok = '1' and rr >= 0 and rr < t then
              if r.v2 = '1' then rr := shift_right(rr, 1); end if;
              r_k <= to_integer(rr);
              rj <= (others => '0');
              rs <= R_CRD;
            else
              ri <= ri + 1;
            end if;
          end if;
        when R_CRD =>
          r_clk <= r_clk + 1;
          if rj = runs(ri).n then
            ri <= ri + 1;
            rs <= R_RUN;
          else
            z_ra <= runs(ri).c0 + rj;
            rs <= R_CC;
          end if;
        when R_CC =>
          r_clk <= r_clk + 1;
          code := to_integer(unsigned(z_rd(5 downto 0)));
          cx := resize(signed(z_rd(16 downto 6)), 13);
          slot := HF_SLOT(ZF * 64 + code);
          if slot < 0 then
            rj <= rj + 1;
            rs <= R_CRD;
          else
            if runs(ri).v2 = '1' then
              r_xs <= cx + shift_left(to_signed(HF_OFF(ZF * 64 + r_k), 13), 1);
            else
              r_xs <= cx + to_signed(HF_OFF(ZF * 64 + r_k), 13);
            end if;
            r_base <= to_unsigned(HF_SLOT_BASE(ZF * 64 + slot) + HF_ROW_WORDS(ZF * 64 + r_k), 15);
            rw <= 0;
            rs <= R_W;
          end if;
        when R_W =>
          r_clk <= r_clk + 1;
          f_ra <= r_base + rw;
          s.v := '1';
          if runs(ri).h2 = '1' then
            s.pos := r_xs + to_signed(4 * rw, 13);
          else
            s.pos := r_xs + to_signed(2 * rw, 13);
          end if;
          s.h2 := runs(ri).h2;
          s.win := runs(ri).win;
          sp0 <= s;
          if rw = ZWPR - 1 then
            rj <= rj + 1;
            rs <= R_CRD;
          else
            rw <= rw + 1;
          end if;
        when R_DRAIN =>
          r_clk <= r_clk + 1;
          if rd_t = 3 then
            rs <= R_IDLE;
          else
            rd_t <= rd_t + 1;
          end if;
      end case;
      -- a line's start: the ink of row px_y + 4 (la_col = 0 shows the row on px next)
      if la_col = 0 then
        -- the frame's runs must be in place before row 0's ink is drawn (row V_TOTAL - 4)
        assert not (la_row = V_TOTAL - 4 and fs /= F_IDLE)
          report "gpu_hud_stamp: the frame setup ran past row 0's ink" severity failure;
        assert rs = R_IDLE report "gpu_hud_stamp: the ink rasteriser overran its line" severity failure;
        if rs /= R_IDLE then ovr <= '1'; end if;
        if to_integer(la_row) + 4 >= V_TOTAL then
          r_t <= to_signed(to_integer(la_row) + 4 - V_TOTAL, 12);
        else
          r_t <= to_signed(to_integer(la_row) + 4, 12);
        end if;
        iw_slot <= ptr + 5;                       -- the new row's ring row + 4
        zk_last <= r_clk;
        ri <= 0;
        r_clk <= to_unsigned(1, 11);
        rs <= R_RUN;
      end if;
      -- the side band beside the ROM read (MEM_LAT = 3): the word's pixels on f_rd
      sp(1) <= sp0;
      sp(2 to 3) <= sp(1 to 2);
      for w in 0 to 1 loop
        for l in 0 to 7 loop
          iw_we(w, l) <= '0';
        end loop;
      end loop;
      s := sp(3);
      if s.v = '1' then
        if s.h2 = '1' then hs := 2; else hs := 1; end if;
        for tx in 0 to 1 loop
          bitv := f_rd(tx);
          for e in 0 to 1 loop
            if e < hs then
              p := s.pos + to_signed(tx * hs + e, 13);
              if bitv = '1' and p >= 0 and p < H_ACTIVE then
                iw_we(s.win, to_integer(unsigned(p(2 downto 0)))) <= '1';
                iw_a(s.win, to_integer(unsigned(p(2 downto 0)))) <= unsigned(p(9 downto 3));
              end if;
            end if;
          end loop;
        end loop;
      end if;
      if rst = '1' then
        rs <= R_IDLE;
        ovr <= '0';
      end if;
    end if;
  end process;

  -- ================================================================ the rings
  -- the outline ring rows' columns: row optr (this row) is written at x1 - 3; row
  -- optr - k (row y - k) is read at x1 - 3 - k
  gen_oc : for s in 0 to 3 generate
    process (x1, optr)
      variable k : natural range 0 to 3;
    begin
      k := to_integer(optr - to_unsigned(s, 2));
      ocol(s) <= signed(resize(x1, 13)) - 3 - k;
    end process;
  end generate;

  gen_w : for w in 0 to 1 generate
    type q_t is array (0 to 7, 0 to 7) of std_logic;
    signal iq : q_t;                                   -- ink: ring row, lane
    type oq_t is array (0 to 3, 0 to 7) of std_logic;
    signal oq : oq_t;                                  -- outline: ring row, lane
  begin
    -- ---- the ink ring: 8 rows x 8 lanes of 100 x 1
    gen_s : for s in 0 to 7 generate
      gen_l : for l in 0 to 7 generate
        signal mem : lane_t := (others => "0");
        attribute ram_style of mem : signal is "distributed";
        signal a : unsigned(6 downto 0) := (others => '0');
        signal we, d : std_logic := '0';
      begin
        -- the rasteriser writes its target row; the window side clears row y - 3 (ring
        -- row ptr + 5) at the column it reads; every other row is only read
        process (iw_slot, iw_we, iw_a, ptr, px_x)
        begin
          we <= '0';
          d <= '0';
          a <= px_x(9 downto 3);
          if iw_slot = s then
            we <= iw_we(w, l);
            a <= iw_a(w, l);
            d <= '1';
          elsif ptr + 5 = s and px_x < H_ACTIVE and px_x(2 downto 0) = l then
            we <= '1';
          end if;
        end process;
        process (clk)
        begin
          if rising_edge(clk) then
            if we = '1' and a < 100 then
              mem(to_integer(a)) <= (0 => d);
            end if;
          end if;
        end process;
        iq(s, l) <= mem(to_integer(a))(0) when a < 100 else '0';
      end generate;
      -- ring row s at px_x (0 past the picture)
      ink_rd(w, s) <= iq(s, to_integer(px_x(2 downto 0))) when px_x < H_ACTIVE else '0';
    end generate;

    -- ---- the outline ring: 4 rows x 8 lanes of 100 x 1
    gen_os : for s in 0 to 3 generate
      gen_ol : for l in 0 to 7 generate
        signal mem : lane_t := (others => "0");
        attribute ram_style of mem : signal is "distributed";
        signal a : unsigned(6 downto 0) := (others => '0');
        signal we : std_logic := '0';
      begin
        process (ocol, optr, x1)
          variable c : signed(12 downto 0);
        begin
          c := ocol(s);
          we <= '0';
          a <= unsigned(c(9 downto 3));
          if optr = s and c >= 0 and c < H_ACTIVE and unsigned(c(2 downto 0)) = l then
            we <= '1';
          end if;
        end process;
        process (clk)
        begin
          if rising_edge(clk) then
            if we = '1' then
              mem(to_integer(a)) <= (0 => owr(w));
            end if;
          end if;
        end process;
        oq(s, l) <= mem(to_integer(a))(0) when a < 100 else '0';
      end generate;
      out_rd(w, s) <= oq(s, to_integer(unsigned(ocol(s)(2 downto 0))))
                      when ocol(s) >= 0 and ocol(s) < H_ACTIVE else '0';
    end generate;

    -- ---- P1: the outline at x1 - 3 from the ink rows' bits x1 - 6 .. x1 (isr after
    -- the shift); the shadow from the outline rows; the black of x1 - 3
    process (isr, out_rd, optr, x1)
      variable o, sh : std_logic;
      variable dx : natural;
      variable k : natural range 0 to 3;
      variable c : signed(12 downto 0);
    begin
      o := '0';
      for dy in -3 to 3 loop
        if dy = -3 or dy = 3 then dx := 1; elsif dy = -2 or dy = 2 then dx := 2; else dx := 3; end if;
        for j in 3 - dx to 3 + dx loop
          o := o or isr(w, dy)(j);
        end loop;
      end loop;
      c := signed(resize(x1, 13)) - 3;
      if c < 0 or c >= H_ACTIVE then o := '0'; end if;
      owr(w) <= o;
      sh := '0';
      for s in 0 to 3 loop
        k := to_integer(optr - to_unsigned(s, 2));
        if k /= 0 then sh := sh or out_rd(w, s); end if;
      end loop;
      if c < 0 or c >= H_ACTIVE then sh := '0'; end if;
      bk(w) <= o or sh;
    end process;
  end generate;

  -- ---- P0 -> P1 -> P2 registers
  win : process (clk)
    variable o : o_t;
    variable xx : signed(12 downto 0);
    variable ink, bl : std_logic;
    variable rw_st : rowst_t;
  begin
    if rising_edge(clk) then
      for w in 0 to 1 loop
        -- P0: the ink rows y - 3 .. y + 3 at px_x shift in (index 0: the newest column)
        for dy in -3 to 3 loop
          isr(w, dy) <= ink_rd(w, ring(ptr, dy)) & isr(w, dy)(0 to 5);
        end loop;
        -- P1: black and ink of x1 - 3
        blk_sr(w) <= bk(w) & blk_sr(w)(0 to 1);
        ink_sr(w) <= isr(w, 0)(3) & ink_sr(w)(0 to 1);
      end loop;
      -- P2: the slit closed, at x2 - 4; the row's state and clip
      o := O0;
      xx := signed(resize(x2, 13)) - 4;
      for w in 0 to 1 loop
        rw_st := crow(w);
        ink := ink_sr(w)(1);
        bl := blk_sr(w)(1) or (blk_sr(w)(2) and blk_sr(w)(0));
        if rw_st.act = '0' or rw_st.rowoff = '1' or xx < 0 or xx >= H_ACTIVE then
          ink := '0';
          bl := '0';
        elsif rw_st.clip = '1' and not (xx >= signed(resize(rw_st.cx0, 13)) and xx < signed(resize(rw_st.cx1, 13))) then
          ink := '0';
          bl := '0';
        end if;
        o.ink(w) := ink;
        o.blk(w) := bl;
      end loop;
      o.swap := c_swap;
      od(0) <= o;
      fd(0) <= crow(0).fill & crow(1).fill;
      for i in 1 to OUT_LAT - OWN_LAT loop
        od(i) <= od(i - 1);
        fd(i) <= fd(i - 1);
      end loop;
    end if;
  end process;

  z_ink <= od(OUT_LAT - OWN_LAT).ink;
  z_blk <= od(OUT_LAT - OWN_LAT).blk;
  z_swap <= od(OUT_LAT - OWN_LAT).swap;
  z_fill0 <= fd(OUT_LAT - OWN_LAT)(23 downto 12);
  z_fill1 <= fd(OUT_LAT - OWN_LAT)(11 downto 0);
end architecture;
