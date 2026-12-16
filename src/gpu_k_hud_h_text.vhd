-- gpu_hud_text: the HUD's text rasteriser and its line buffer (design sections
-- 22.2 and 22.6; the twin's hudhw.text_line, equal to hud2.plate_row and
-- hud2.vtext_row for the EB legend, the type under the needle and the readout over
-- it).
--
-- Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: none.
--
-- Equals hudhw.text_line row by row, cycle count included.
--
-- Boundary: go (one cycle) draws row y_t into bank wbank from the frame's run lists
-- (plate, under, over; the run RAM and the cell RAM read asynchronously through
-- r_ra/r_rd and c_ra/c_rd); busy until the row is drawn; clocks: the last row's
-- cycles. The pixel side reads bank rbank at px_x when px_en is high and clears
-- what it read; t_code (0: nothing), t_col and t_over (the run is the readout over
-- the needle) follow two cycles later.
-- Per run on the row (its rows, its clip rows): the run's fill at ROM row k into
-- the line's tag table (the tag is the run's RAM slot). Per cell: its glyph's
-- window, two texels a cycle from the face's ROM (MEM_LAT = 3; faces Q and E from
-- LUT tables with the same latency), each texel written by a single-cycle
-- read-modify-write: within a run the higher rank wins (hud2.RANK), across runs the
-- later one where it is not 0; face E's and the one-bit faces' later cell wins.
-- The buffer stores code and tag (8 bits); the colour is resolved at read time
-- from the tag table (0, black, half(fill), fill; one-bit: fill; face E: black,
-- fill).
-- Longest-path candidate: the read-modify-write (the old word's async read, the
-- rank compare, the write enable) in one cycle.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_hud_pkg.all;
use work.gpu_hud_const_pkg.all;

entity gpu_hud_text is
  generic (G_FLAT : boolean := false);
  port (
    clk    : in  std_logic;
    rst    : in  std_logic;
    go     : in  std_logic;
    y_t    : in  unsigned(9 downto 0);
    wbank  : in  std_logic;
    n_run  : in  cnt4_t;
    r_ra   : out unsigned(5 downto 0) := (others => '0');
    r_rd   : in  std_logic_vector(RROW_W - 1 downto 0);
    c_ra   : out unsigned(8 downto 0) := (others => '0');
    c_rd   : in  std_logic_vector(CELL_W - 1 downto 0);
    busy   : out std_logic;
    clocks : out unsigned(10 downto 0);
    px_en  : in  std_logic;
    px_x   : in  unsigned(9 downto 0);
    rbank  : in  std_logic;
    t_code : out unsigned(1 downto 0);
    t_col  : out unsigned(11 downto 0);
    t_over : out std_logic
  );
end entity;

architecture rtl of gpu_hud_text is
  constant MEM_LAT : natural := 3;
  constant F_H : natural := 0;
  constant F_W : natural := 1;
  constant F_T : natural := 2;
  constant F_Q : natural := 3;
  constant F_P : natural := 4;
  constant F_E : natural := 6;

  type st_t is (S_IDLE, S_R_RD, S_R_C, S_R_F, S_C_RD, S_C_C, S_C_A, S_W, S_DRAIN);
  signal state : st_t := S_IDLE;
  signal list : natural range 0 to 3 := 0;
  signal ri : natural range 0 to 63 := 0;
  signal y : signed(11 downto 0) := (others => '0');
  signal wb : std_logic := '0';
  signal cyc : unsigned(10 downto 0) := (others => '0');
  signal rq : rrow_t;
  signal tag : unsigned(5 downto 0) := (others => '0');
  signal face : natural range 0 to 7 := 0;
  signal kind : natural range 0 to 3 := 0;
  signal k : natural range 0 to 63 := 0;
  signal fbase : natural range 0 to 65535 := 0;
  signal ci : unsigned(8 downto 0) := (others => '0');
  signal cn : natural range 0 to 63 := 0;
  signal cx : signed(10 downto 0) := (others => '0');
  signal ccode : natural range 0 to 63 := 0;
  signal slot : natural range 0 to 63 := 0;
  signal xs : signed(11 downto 0) := (others => '0');
  signal waddr : unsigned(15 downto 0) := (others => '0');
  signal wleft : natural range 0 to 31 := 0;
  signal drain : natural range 0 to 7 := 0;

  -- the font read pipeline: the side band of each word read, MEM_LAT stages
  type side_t is record
    v    : std_logic;
    px   : signed(11 downto 0);
    tag  : unsigned(5 downto 0);
    kind : natural range 0 to 3;
    face : natural range 0 to 7;
    clip : std_logic;
    cx0, cx1 : unsigned(9 downto 0);
  end record;
  constant SIDE0 : side_t := ('0', (others => '0'), (others => '0'), 0, 0, '0', (others => '0'),
                              (others => '0'));
  type side_pipe_t is array (1 to MEM_LAT) of side_t;
  signal sp : side_pipe_t := (others => SIDE0);
  signal re : std_logic;
  signal ra : unsigned(15 downto 0);
  signal rd_h4, rd_w4, rd_t4 : std_logic_vector(3 downto 0);
  signal rd_p2 : std_logic_vector(1 downto 0);
  type lut_pipe_t is array (1 to MEM_LAT) of std_logic_vector(3 downto 0);
  signal q_pipe, e_pipe : lut_pipe_t := (others => (others => '0'));

  -- the line buffer: bank b, parity p is memory b * 2 + p: 400 words of code & tag
  type half_t is array (0 to 399) of std_logic_vector(7 downto 0);
  attribute ram_style : string;
  type a4_t is array (0 to 3) of natural range 0 to 511;
  type w4_t is array (0 to 3) of std_logic_vector(7 downto 0);
  signal lq : w4_t := (others => (others => '0'));
  -- the read-modify-write's two pixels: their memory (parity), address, data
  signal rmw_a : a4_t;                       -- by parity 0, 1 (the draw bank)
  signal rmw_we : std_logic_vector(0 to 1);
  signal rmw_wd : w4_t;

  -- the tag tables: bank b, tag t: kind & fill
  type tt_t is array (0 to 127) of std_logic_vector(13 downto 0);
  signal tt : tt_t := (others => (others => '0'));
  signal tt_we : std_logic := '0';
  signal tt_wa : natural range 0 to 127 := 0;
  signal tt_wd : std_logic_vector(13 downto 0) := (others => '0');

  signal dr_act : std_logic;                 -- drawing (or draining): the draw bank is the walk's
  signal px_q : std_logic_vector(7 downto 0) := (others => '0');
  signal px_on : std_logic := '0';
  signal px_b : std_logic := '0';

  function rnk(kd : natural; v : unsigned(1 downto 0)) return natural is
  begin
    if kd = 1 then
      case v is
        when "01" => return 2;
        when "10" => return 1;
        when "11" => return 3;
        when others => return 0;
      end case;
    end if;
    return to_integer(v);
  end function;

  function kind_of(f : natural) return natural is
  begin
    return HF_KIND(f);
  end function;

begin
  busy <= '0' when state = S_IDLE else '1';
  dr_act <= '0' when state = S_IDLE else '1';
  r_ra <= to_unsigned(LIST_BASE(list) + ri, 6) when list < 3 and LIST_BASE(list) + ri < 64 else (others => '0');
  c_ra <= ci;

  -- ---------------------------------------------------------------- the face ROMs
  re <= '1' when state = S_W else '0';
  ra <= waddr;
  u_h : entity work.gpu_mem_hud_h generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => re, ra0 => ra(13 downto 0), rd0 => rd_h4);
  u_w : entity work.gpu_mem_hud_w generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => re, ra0 => ra(12 downto 0), rd0 => rd_w4);
  u_t : entity work.gpu_mem_hud_t generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => re, ra0 => ra(13 downto 0), rd0 => rd_t4);
  u_p : entity work.gpu_mem_hud_p generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => re, ra0 => ra(11 downto 0), rd0 => rd_p2);
  -- faces Q and E: LUT tables, read through MEM_LAT registers
  process (clk)
  begin
    if rising_edge(clk) then
      if re = '1' then
        if to_integer(ra) < HFONT_Q'length then
          q_pipe(1) <= std_logic_vector(to_unsigned(HFONT_Q(to_integer(ra)), 4));
        else
          q_pipe(1) <= (others => '0');
        end if;
        if to_integer(ra) < HFONT_E'length then
          e_pipe(1) <= std_logic_vector(to_unsigned(HFONT_E(to_integer(ra)), 4));
        else
          e_pipe(1) <= (others => '0');
        end if;
      end if;
      for s in 2 to MEM_LAT loop
        q_pipe(s) <= q_pipe(s - 1);
        e_pipe(s) <= e_pipe(s - 1);
      end loop;
    end if;
  end process;

  -- ---------------------------------------------------------------- the walk
  walk : process (clk)
    variable kk, sl : integer;
    variable ok : boolean;
    variable s0 : side_t;
  begin
    if rising_edge(clk) then
      tt_we <= '0';
      if state /= S_IDLE then
        cyc <= cyc + 1;
      end if;
      s0 := SIDE0;
      case state is
        when S_IDLE =>
          if go = '1' then
            list <= 0;
            ri <= 0;
            y <= signed(resize(y_t, 12));
            wb <= wbank;
            cyc <= to_unsigned(1, 11);
            state <= S_R_RD;
          end if;

        when S_R_RD =>
          if ri = to_integer(n_run(list)) then
            ri <= 0;
            if list = 2 then
              drain <= MEM_LAT + 1;
              state <= S_DRAIN;
            else
              list <= list + 1;
            end if;
          else
            rq <= unpack(r_rd);
            tag <= to_unsigned(LIST_BASE(list) + ri, 6);
            state <= S_R_C;
          end if;

        when S_R_C =>
          face <= to_integer(rq.face);
          kind <= kind_of(to_integer(rq.face));
          kk := to_integer(y) - to_integer(rq.y) + HF_TOP(to_integer(rq.face));
          ok := kk >= 0 and kk < HF_ROWS(to_integer(rq.face));
          if rq.clip = '1' and not (rq.cy0 <= y and y < rq.cy1) then
            ok := false;
          end if;
          if ok then
            k <= kk;
            fbase <= FILL_BASE(to_integer(rq.fill));
            state <= S_R_F;
          else
            ri <= ri + 1;
            state <= S_R_RD;
          end if;

        when S_R_F =>
          tt_we <= '1';
          if wb = '1' then tt_wa <= 64 + to_integer(tag); else tt_wa <= to_integer(tag); end if;
          tt_wd <= std_logic_vector(to_unsigned(kind, 2)) & std_logic_vector(to_unsigned(FILL_ROM(fbase + k), 12));
          ci <= rq.c0;
          cn <= to_integer(rq.n);
          state <= S_C_RD;

        when S_C_RD =>
          if cn = 0 then
            ri <= ri + 1;
            state <= S_R_RD;
          else
            cx <= signed(c_rd(16 downto 6));
            ccode <= to_integer(unsigned(c_rd(5 downto 0)));
            state <= S_C_C;
          end if;

        when S_C_C =>
          sl := HF_SLOT(face * 64 + ccode);
          if sl < 0 then
            ci <= ci + 1;
            cn <= cn - 1;
            state <= S_C_RD;
          else
            slot <= sl;
            xs <= resize(cx, 12) + HF_OFF(face * 64 + k);
            state <= S_C_A;
          end if;

        when S_C_A =>
          waddr <= to_unsigned(HF_SLOT_BASE(face * 64 + slot) + HF_ROW_WORDS(face * 64 + k), 16);
          wleft <= HF_WPR(face);
          state <= S_W;

        when S_W =>
          s0.v := '1';
          s0.px := xs;
          s0.tag := tag;
          s0.kind := kind;
          s0.face := face;
          s0.clip := rq.clip;
          s0.cx0 := rq.cx0;
          s0.cx1 := rq.cx1;
          waddr <= waddr + 1;
          xs <= xs + 2;
          if wleft = 1 then
            ci <= ci + 1;
            cn <= cn - 1;
            state <= S_C_RD;
          else
            wleft <= wleft - 1;
          end if;

        when S_DRAIN =>
          if drain = 0 then
            clocks <= cyc;
            state <= S_IDLE;
          else
            drain <= drain - 1;
          end if;
      end case;
      sp(1) <= s0;
      for s in 2 to MEM_LAT loop
        sp(s) <= sp(s - 1);
      end loop;
      if rst = '1' then
        state <= S_IDLE;
        sp <= (others => SIDE0);
      end if;
    end if;
  end process;

  -- ---------------------------------------------------------------- read-modify-write
  -- the word's two texels (column 2w in the low bits): pixels px and px + 1, one in
  -- each parity's memory
  rmw_addr : process (all)
    variable p : signed(11 downto 0);
  begin
    rmw_a <= (others => 0);
    for n in 0 to 1 loop
      p := sp(MEM_LAT).px + n;
      if p >= 0 and p < 800 then
        rmw_a(to_integer(unsigned(p(0 downto 0)))) <= to_integer(unsigned(p(10 downto 1)));
      end if;
    end loop;
  end process;

  rmw : process (all)
    variable wd : std_logic_vector(3 downto 0);
    variable t : unsigned(1 downto 0);
    variable p : signed(11 downto 0);
    variable par : natural range 0 to 1;
    variable old : std_logic_vector(7 downto 0);
    variable wr : boolean;
    variable s : side_t;
  begin
    s := sp(MEM_LAT);
    case s.face is
      when F_H => wd := rd_h4;
      when F_W => wd := rd_w4;
      when F_T => wd := rd_t4;
      when F_Q => wd := q_pipe(MEM_LAT);
      when F_E => wd := e_pipe(MEM_LAT);
      when others => wd := "00" & rd_p2;
    end case;
    rmw_we <= "00";
    rmw_wd <= (others => (others => '0'));
    for n in 0 to 1 loop
      if s.face = F_P then
        t := "0" & wd(n);
      elsif n = 0 then
        t := unsigned(wd(1 downto 0));
      else
        t := unsigned(wd(3 downto 2));
      end if;
      p := s.px + n;
      par := to_integer(unsigned(p(0 downto 0)));
      wr := s.v = '1' and t /= "00" and p >= 0 and p < 800;
      if s.clip = '1' and not (p >= signed(resize(s.cx0, 12)) and p < signed(resize(s.cx1, 12))) then
        wr := false;
      end if;
      if wb = '1' then old := lq(2 + par); else old := lq(par); end if;
      if s.kind <= 1 and unsigned(old(5 downto 0)) = s.tag
         and rnk(s.kind, t) <= rnk(s.kind, unsigned(old(7 downto 6))) then
        wr := false;
      end if;
      if wr then
        rmw_we(par) <= '1';
        rmw_wd(par) <= std_logic_vector(t) & std_logic_vector(s.tag);
      end if;
    end loop;
  end process;

  -- the four memories: the draw bank's by the read-modify-write, the read bank's by
  -- the pixel side (read, then cleared)
  gen_mem : for m in 0 to 3 generate
    function bank_of(x : natural) return std_logic is
    begin
      if x >= 2 then return '1'; end if;
      return '0';
    end function;
    constant B : std_logic := bank_of(m);
    constant P : natural := to_integer(to_unsigned(m, 2)(0 downto 0));
    signal mem : half_t := (others => (others => '0'));
    attribute ram_style of mem : signal is "distributed";
    signal writing, we : std_logic;
    signal wd : std_logic_vector(7 downto 0);
    signal addr : natural range 0 to 511;
  begin
    writing <= '1' when B = wb and dr_act = '1' else '0';
    addr <= rmw_a(P) when writing = '1' else to_integer(px_x(9 downto 1));
    lq(m) <= mem(addr) when addr < 400 else (others => '0');
    wd <= rmw_wd(P) when writing = '1' else (others => '0');
    we <= '0' when addr >= 400 else
          rmw_we(P) when writing = '1' else
          px_en when B = rbank and to_integer(px_x(0 downto 0)) = P else '0';
    process (clk)
    begin
      if rising_edge(clk) then
        if we = '1' then
          mem(addr) <= wd;
        end if;
      end if;
    end process;
  end generate;

  -- ---------------------------------------------------------------- the tag tables
  process (clk)
  begin
    if rising_edge(clk) then
      if tt_we = '1' then
        tt(tt_wa) <= tt_wd;
      end if;
    end if;
  end process;

  -- ---------------------------------------------------------------- the pixel side
  pixel : process (clk)
    variable m : natural range 0 to 3;
    variable e : std_logic_vector(13 downto 0);
    variable code : unsigned(1 downto 0);
    variable fill : unsigned(11 downto 0);
    variable t : natural range 0 to 63;
  begin
    if rising_edge(clk) then
      -- stage 1: the word (cleared by the memory process in this same cycle)
      if rbank = '1' then m := 2; else m := 0; end if;
      m := m + to_integer(px_x(0 downto 0));
      if px_en = '1' then px_q <= lq(m); else px_q <= (others => '0'); end if;
      px_b <= rbank;
      -- stage 2: the colour from the tag table
      code := unsigned(px_q(7 downto 6));
      t := to_integer(unsigned(px_q(5 downto 0)));
      if px_b = '1' then e := tt(64 + t); else e := tt(t); end if;
      fill := unsigned(e(11 downto 0));
      t_code <= code;
      t_col <= (others => '0');
      case to_integer(unsigned(e(13 downto 12))) is
        when 3 =>                                     -- one bit: 1 is the fill
          if code /= "00" then t_col <= fill; end if;
        when 2 =>                                     -- face E: 1 black, 2 the fill
          if code = "10" then t_col <= fill; end if;
        when others =>                                -- two bits: black, half, fill
          if code = "10" then t_col <= half(fill);
          elsif code = "11" then t_col <= fill; end if;
      end case;
      if t >= LIST_BASE(2) and t < LIST_BASE(2) + LIST_MAX(2) and code /= "00" then
        t_over <= '1';
      else
        t_over <= '0';
      end if;
    end if;
  end process;

end architecture;
