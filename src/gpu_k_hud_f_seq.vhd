-- gpu_hud_seq: the HUD's frame-setup sequencer (design section 22.6; the twin's
-- hudseq.tables). It walks the generated screen program (gpu_hud_const_pkg) once a
-- frame and writes the frame tables the line rasterisers read.
--
-- Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: none.
--
-- Equals hudseq.tables: the frame's shapes, runs and cells, and its cycle count.
--
-- Boundary: start (one cycle) with fl, regs and bcd held steady until busy falls;
-- the write ports of the shape, run, cell and stamp-cell RAMs; the counts. The
-- tables equal hudseq.tables word for word (tests/vhdl/test_vhdl_hud_lines.py,
-- through the line buffers they produce).
--   shapes   2 cycles an entry: the entry and its condition's terms read through
--            registers; then the condition (an AND of six term bits) and, if it
--            holds, the row moved by its register (a mux: 0, +v, -v, +16 v) written.
--   pass 1   2 cycles a text entry, 2 a token of an enabled one, 1 to finish: its
--            codes' advances summed (a literal, or a BCD nibble with the leading-
--            zero rule), the face's gap and slant, x2 at hscale 2; its width and,
--            for a "g" entry, the total of it and the "a" entries after it, into
--            LUT RAM by entry.
--   pass 2   2 cycles an entry, 2 a token, 1 for the run: x by the alignment, the
--            cells (x, code) into the type's or the stamp's cell RAM, the run row
--            into its list.
-- The tables are written in vertical blanking only; nothing reads them then.
-- Longest-path candidate: the condition's six-way term mux and AND (a 154:1 mux
-- each) feeding the write enable; it is one cycle after the terms are registered.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_hud_pkg.all;
use work.gpu_hud_const_pkg.all;

entity gpu_hud_seq is
  port (
    clk     : in  std_logic;
    rst     : in  std_logic;
    start   : in  std_logic;
    fl      : in  std_logic_vector(FL_BITS - 1 downto 0);
    regs    : in  hud_regs_t;
    bcd     : in  hud_bcd_t;
    busy    : out std_logic;
    clocks  : out unsigned(15 downto 0);            -- the last setup's cycles
    -- shape RAM
    s_we    : out std_logic;
    s_wa    : out unsigned(6 downto 0);
    s_wd    : out std_logic_vector(SROW_W - 1 downto 0);
    n_shape : out unsigned(7 downto 0);
    -- run RAM (the four lists at LIST_BASE)
    r_we    : out std_logic;
    r_wa    : out unsigned(5 downto 0);
    r_wd    : out std_logic_vector(RROW_W - 1 downto 0);
    n_run   : out cnt4_t;
    -- the type's cells and the stamp's
    c_we    : out std_logic;
    c_wa    : out unsigned(8 downto 0);
    z_we    : out std_logic;
    z_wa    : out unsigned(5 downto 0);
    cz_wd   : out std_logic_vector(CELL_W - 1 downto 0)
  );
end entity;

architecture rtl of gpu_hud_seq is
  type st_t is (S_IDLE, S_SH_A, S_SH_B, S_T_A, S_T_B, S_TOK_A, S_TOK_B, S_FIN, S_RUN, S_FLUSH);
  signal state : st_t := S_IDLE;
  signal pass2 : std_logic := '0';
  signal terms : std_logic_vector(0 to N_TERMS - 1) := (others => '0');
  type ct_t is array (0 to COND_TERMS - 1) of natural range 0 to 255;
  signal ct : ct_t := (others => 0);
  signal i : natural range 0 to 1023 := 0;
  signal cyc : unsigned(15 downto 0) := (others => '0');

  -- the entry being worked on (registered ROM reads)
  signal e_disc : std_logic := '0';
  signal e_y0, e_y1, e_y, e_cy0, e_cy1 : signed(11 downto 0) := (others => '0');
  signal e_xl, e_xr : signed(15 downto 0) := (others => '0');
  signal e_sl, e_sr : signed(5 downto 0) := (others => '0');
  signal e_grad : unsigned(5 downto 0) := (others => '0');
  signal e_colour : unsigned(11 downto 0) := (others => '0');
  signal e_reg : natural range 0 to 7 := 0;
  signal e_k : unsigned(7 downto 0) := (others => '0');
  signal e_face : natural range 0 to 7 := 0;
  signal e_x : signed(11 downto 0) := (others => '0');
  signal e_align : natural range 0 to 7 := 0;
  signal e_tok0 : natural range 0 to 4095 := 0;
  signal e_ntok : natural range 0 to 63 := 0;
  signal e_ky, e_kc0, e_kc1 : integer range -1 to 1 := 0;
  signal e_clip : std_logic := '0';
  signal e_cx0, e_cx1 : unsigned(9 downto 0) := (others => '0');
  signal e_dest : natural range 0 to 3 := 0;
  signal e_fill : unsigned(5 downto 0) := (others => '0');
  signal e_vs2, e_hs2 : std_logic := '0';

  -- the token walk
  signal j : natural range 0 to 4095 := 0;
  signal left : natural range 0 to 63 := 0;
  signal tok : unsigned(9 downto 0) := (others => '0');
  signal wacc : signed(11 downto 0) := (others => '0');
  signal last : natural range 0 to 63 := 0;
  signal ncode : natural range 0 to 63 := 0;
  signal x : signed(11 downto 0) := (others => '0');
  signal c_first : unsigned(8 downto 0) := (others => '0');

  -- pass 1's results by entry (LUT RAM), and the "g" group's running total
  type w_ram_t is array (0 to 255) of signed(11 downto 0);
  signal width_ram, tot_ram : w_ram_t := (others => (others => '0'));
  signal en_ram : std_logic_vector(0 to 255) := (others => '0');
  signal head : integer range -1 to 255 := -1;
  signal acc : signed(11 downto 0) := (others => '0');
  signal w_q, tot_q : signed(11 downto 0) := (others => '0');
  signal en_q : std_logic := '0';
  signal xend : signed(11 downto 0) := (others => '0');

  signal ns : natural range 0 to 255 := 0;
  signal nr : cnt4_t := (others => (others => '0'));
  signal nc : natural range 0 to 1023 := 0;
  signal nz : natural range 0 to 255 := 0;

  function kmul(k : unsigned(1 downto 0); v : signed(11 downto 0); w : natural) return signed is
  begin
    case k is
      when "01" => return resize(v, w);
      when "10" => return -resize(v, w);
      when "11" => return shift_left(resize(v, w), 4);
      when others => return to_signed(0, w);
    end case;
  end function;

  function kone(k : integer; v : signed(11 downto 0)) return signed is
  begin
    if k = 1 then return v; elsif k = -1 then return -v; end if;
    return to_signed(0, 12);
  end function;

  function cond_term(c : natural; t : natural) return natural is
  begin
    case t is
      when 0 => return COND_T0(c);
      when 1 => return COND_T1(c);
      when 2 => return COND_T2(c);
      when 3 => return COND_T3(c);
      when 4 => return COND_T4(c);
      when others => return COND_T5(c);
    end case;
  end function;

  function holds(tb : std_logic_vector(0 to N_TERMS - 1); c : ct_t) return boolean is
  begin
    for t in 0 to COND_TERMS - 1 loop
      if tb(c(t)) = '0' then return false; end if;
    end loop;
    return true;
  end function;

  -- a token's code, or 64 when its leading-zero rule omits it (hudseq._dig)
  function tok_code(tk : unsigned(9 downto 0); bc : hud_bcd_t) return natural is
    variable v : unsigned(23 downto 0);
    variable nib, top : natural;
    variable zero : boolean;
    variable d : natural;
  begin
    if tk(9) = '0' then
      return to_integer(tk(5 downto 0));
    end if;
    v := bc(to_integer(tk(8 downto 6)));
    nib := to_integer(tk(5 downto 3));
    top := to_integer(tk(2 downto 0));
    if top /= 7 and nib > 0 then
      zero := true;
      for n in 0 to 5 loop
        if n >= nib and n <= top and v(4 * n + 3 downto 4 * n) /= "0000" then
          zero := false;
        end if;
      end loop;
      if zero then return 64; end if;
    end if;
    d := to_integer(shift_right(v, 4 * nib)(3 downto 0));
    if d < 10 then return TOK_DIGIT0 + d; end if;
    return TOK_MINUS;
  end function;

begin
  busy <= '0' when state = S_IDLE else '1';
  n_shape <= to_unsigned(ns, 8);
  n_run <= nr;

  process (clk)
    variable ok : boolean;
    variable v : signed(11 downto 0);
    variable r : srow_t;
    variable rr : rrow_t;
    variable code : natural range 0 to 64;
    variable w, x0 : signed(11 downto 0);
    variable c : natural range 0 to 255;
    variable ent : natural range 0 to 1023;
  begin
    if rising_edge(clk) then
      s_we <= '0';
      r_we <= '0';
      c_we <= '0';
      z_we <= '0';
      if state /= S_IDLE then
        cyc <= cyc + 1;
      end if;
      case state is
        when S_IDLE =>
          if start = '1' then
            terms <= hud_terms(fl);
            i <= 0;
            ns <= 0;
            nr <= (others => (others => '0'));
            nc <= 0;
            nz <= 0;
            head <= -1;
            acc <= (others => '0');
            pass2 <= '0';
            cyc <= to_unsigned(1, 16);
            state <= S_SH_A;
          end if;

        -- ---------------------------------------------------------------- shapes
        when S_SH_A =>
          if i = N_SHAPE_E then
            i <= 0;
            state <= S_T_A;
          else
            c := SE_COND(i);
            for t in 0 to COND_TERMS - 1 loop ct(t) <= cond_term(c, t); end loop;
            e_disc <= '0';
            if SE_DISC(i) = 1 then e_disc <= '1'; end if;
            e_y0 <= to_signed(SE_Y0(i), 12);
            e_y1 <= to_signed(SE_Y1(i), 12);
            e_xl <= to_signed(SE_XL(i), 16);
            e_xr <= to_signed(SE_XR(i), 16);
            e_sl <= to_signed(SE_SL(i), 6);
            e_sr <= to_signed(SE_SR(i), 6);
            e_grad <= to_unsigned(SE_GRAD(i), 6);
            e_colour <= to_unsigned(SE_COLOUR(i), 12);
            e_reg <= SE_REG(i);
            e_k <= to_unsigned(SE_K(i), 8);
            state <= S_SH_B;
          end if;

        when S_SH_B =>
          if holds(terms, ct) then
            v := regs(e_reg);
            r.disc := e_disc;
            r.y0 := e_y0 + kmul(e_k(1 downto 0), v, 12);
            r.y1 := e_y1 + kmul(e_k(3 downto 2), v, 12);
            r.xl := e_xl + kmul(e_k(5 downto 4), v, 16);
            r.xr := e_xr + kmul(e_k(7 downto 6), v, 16);
            r.sl := e_sl;
            r.sr := e_sr;
            r.grad := e_grad;
            r.colour := e_colour;
            s_we <= '1';
            s_wa <= to_unsigned(ns, 7);
            s_wd <= pack(r);
            assert ns < SHAPE_SLOTS report "gpu_hud_seq: shape table full" severity failure;
            ns <= ns + 1;
          end if;
          i <= i + 1;
          state <= S_SH_A;

        -- ---------------------------------------------------------------- text entries
        when S_T_A =>
          if i = N_TEXT_E then
            if pass2 = '0' then
              state <= S_FLUSH;
            else
              state <= S_IDLE;
              clocks <= cyc;
            end if;
          else
            c := TE_COND(i);
            for t in 0 to COND_TERMS - 1 loop ct(t) <= cond_term(c, t); end loop;
            e_face <= TE_FACE(i);
            e_x <= to_signed(TE_X(i), 12);
            e_y <= to_signed(TE_Y(i), 12);
            e_align <= TE_ALIGN(i);
            e_tok0 <= TE_TOK0(i);
            e_ntok <= TE_NTOK(i);
            e_reg <= TE_REG(i);
            e_ky <= TE_KY(i);
            e_clip <= '0';
            if TE_CLIP(i) = 1 then e_clip <= '1'; end if;
            e_cx0 <= to_unsigned(TE_CX0(i), 10);
            e_cx1 <= to_unsigned(TE_CX1(i), 10);
            e_cy0 <= to_signed(TE_CY0(i), 12);
            e_cy1 <= to_signed(TE_CY1(i), 12);
            e_kc0 <= TE_KC0(i);
            e_kc1 <= TE_KC1(i);
            e_dest <= TE_DEST(i);
            e_fill <= to_unsigned(TE_FILL(i), 6);
            e_vs2 <= '0';
            if TE_VSCALE(i) = 2 then e_vs2 <= '1'; end if;
            e_hs2 <= '0';
            if TE_HSCALE(i) = 2 then e_hs2 <= '1'; end if;
            en_q <= en_ram(i);
            w_q <= width_ram(i);
            tot_q <= tot_ram(i);
            state <= S_T_B;
          end if;

        when S_T_B =>
          j <= e_tok0;
          left <= e_ntok;
          wacc <= (others => '0');
          ncode <= 0;
          last <= 0;
          if pass2 = '0' then
            ok := holds(terms, ct);
            if ok then en_ram(i) <= '1'; else en_ram(i) <= '0'; end if;
            if ok then
              state <= S_TOK_A;
            else
              i <= i + 1;
              state <= S_T_A;
            end if;
          elsif en_q = '1' then
            -- x by the alignment (hudseq.tables, pass 2)
            case e_align is
              when 1 => x0 := e_x - shift_right(w_q, 1);           -- c
              when 2 => x0 := e_x - w_q;                           -- r
              when 3 => x0 := xend + e_x;                          -- a
              when 4 => x0 := e_x - shift_right(tot_q, 1);         -- g
              when others => x0 := e_x;                            -- l
            end case;
            xend <= x0 + w_q;
            x <= x0;
            if e_dest = 3 then c_first <= to_unsigned(nz, 9); else c_first <= to_unsigned(nc, 9); end if;
            state <= S_TOK_A;
          else
            i <= i + 1;
            state <= S_T_A;
          end if;

        when S_TOK_A =>
          if left = 0 then
            if pass2 = '0' then state <= S_FIN; else state <= S_RUN; end if;
          else
            tok <= to_unsigned(TOK_ROM(j), 10);
            state <= S_TOK_B;
          end if;

        when S_TOK_B =>
          code := tok_code(tok, bcd);
          if code < 64 then
            if pass2 = '0' then
              wacc <= wacc + HF_ADV(e_face * 64 + code);
              last <= code;
              ncode <= ncode + 1;
            else
              if e_dest = 3 then
                z_we <= '1';
                z_wa <= to_unsigned(nz, 6);
                assert nz < ZCELL_SLOTS report "gpu_hud_seq: stamp cells full" severity failure;
                nz <= nz + 1;
              else
                c_we <= '1';
                c_wa <= to_unsigned(nc, 9);
                assert nc < CELL_SLOTS report "gpu_hud_seq: cells full" severity failure;
                nc <= nc + 1;
              end if;
              cz_wd <= std_logic_vector(x(10 downto 0)) & std_logic_vector(to_unsigned(code, 6));
              x <= x + HF_ADV(e_face * 64 + code);
              ncode <= ncode + 1;
            end if;
          end if;
          j <= j + 1;
          left <= left - 1;
          state <= S_TOK_A;

        when S_FIN =>
          -- the width (hudseq._width), then the "g" group's total
          w := wacc;
          if ncode > 0 and last /= TOK_SPACE then
            w := w - HF_GAP(e_face);
          end if;
          w := w + HF_SLANT(e_face);
          if e_hs2 = '1' then w := shift_left(w, 1); end if;
          width_ram(i) <= w;
          if e_align = 3 then
            acc <= acc + e_x + w;
          else
            if head >= 0 then tot_ram(head) <= acc; end if;
            head <= i;
            acc <= w;
          end if;
          i <= i + 1;
          state <= S_T_A;

        when S_FLUSH =>
          if head >= 0 then tot_ram(head) <= acc; end if;
          pass2 <= '1';
          xend <= (others => '0');
          i <= 0;
          state <= S_T_A;

        when S_RUN =>
          v := regs(e_reg);
          rr.face := to_unsigned(e_face, 3);
          rr.y := e_y + kone(e_ky, v);
          rr.c0 := c_first;
          rr.n := to_unsigned(ncode, 6);
          rr.fill := e_fill;
          rr.clip := e_clip;
          rr.cx0 := e_cx0;
          rr.cx1 := e_cx1;
          rr.cy0 := e_cy0 + kone(e_kc0, v);
          rr.cy1 := e_cy1 + kone(e_kc1, v);
          rr.vs2 := e_vs2;
          rr.hs2 := e_hs2;
          r_we <= '1';
          r_wa <= to_unsigned(LIST_BASE(e_dest) + to_integer(nr(e_dest)), 6);
          r_wd <= pack(rr);
          assert to_integer(nr(e_dest)) < LIST_MAX(e_dest) report "gpu_hud_seq: a run list is full"
            severity failure;
          nr(e_dest) <= nr(e_dest) + 1;
          i <= i + 1;
          state <= S_T_A;
      end case;
      if rst = '1' then
        state <= S_IDLE;
        ns <= 0;
        nr <= (others => (others => '0'));
        cyc <= (others => '0');
      end if;
    end if;
  end process;

end architecture;
