-- gpu_face: the 3D build's HUD face, a scanline layer over the composed picture
-- (architecture §7b, ruling R59; the twin's gpu/hud.py overlay).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point:
-- none.
--
-- Equals hud.overlay's three layers in its order: the distance and speed numerals
-- (24 x 32 cells from the 2-bit numeral ROM, shadow first, glyph over it, the face
-- gradient by cell row, red while overspeed), the "M" and "KM/H" labels (the flat
-- font drawn 2x), the banner pill (cap inset and rim by row, gloss or fill, the
-- banner font drawn 2x). Boundary: the look-ahead beam and the current view in;
-- face and face_on out FACE_LAT cycles after la_col shows the pixel (face_on low
-- where no layer draws; the colour is then 0).
--   line setup (la_col = 800, for the next row): the digits and their blanking,
--     each cell's numeral ROM row base (d * 768 + r * 24 by shift-adds), the face
--     colours, the label row, the pill's insets, ends and colours: one cycle, held
--     in the next bank until the commit at la_col = 1055.
--   pixel: cell by compare against 7 column constants, two numeral ROM reads (glyph
--     and shadow), the label bit, the pill comparators, one banner font read; the
--     colour mux after the ROMs: 5 stages.
-- Longest-path candidate: the banner font address (17:1 code mux, code * 256 + row
-- * 16 + column) is registered (bf_ra) before the ROM.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_face is
  generic (G_FLAT : boolean := false);
  port (
    clk     : in  std_logic;
    vw      : in  view_t;                   -- the current view (densha_render's vw_cur)
    la_col  : in  unsigned(10 downto 0);
    la_row  : in  unsigned(9 downto 0);
    face    : out c12_t;
    face_on : out std_logic
  );
end entity;

architecture rtl of gpu_face is
  constant NC : natural := 7;                               -- 4 distance + 3 speed cells
  constant NB : natural := G_HUD_BANNER_CELLS;              -- 17
  constant NUM_ROW_W : natural := G_NUM_W;                  -- 24
  type base_arr is array (0 to NC - 1) of unsigned(12 downto 0);
  type col_arr is array (0 to NC - 1) of c12_t;
  type code_arr is array (0 to NB - 1) of unsigned(5 downto 0);

  function cell_x0(i : natural) return natural is
  begin
    if i < 4 then
      return G_HUD_DIST_X0 + i * G_HUD_NUM_PITCH;
    end if;
    return G_HUD_SPEED_X0 + (i - 4) * G_HUD_NUM_PITCH;
  end function;

  type lregs_t is record
    g_on, s_on : std_logic_vector(0 to NC - 1);   -- the cell draws its glyph / shadow row
    g_base, s_base : base_arr;
    g_col : col_arr;                               -- the face colour at the glyph row
    lab_on : std_logic;
    lab_gr : natural range 0 to 7;
    p_on : std_logic;                              -- the pill crosses this row
    p_lo, p_hi : natural range 0 to 1023;          -- inside: p_lo <= x < p_hi
    e_lo, e_hi : natural range 0 to 1023;          -- the rim: x < e_lo or x >= e_hi
    p_rim : std_logic;                             -- a rim row
    p_body, p_rimc : c12_t;
    t_on : std_logic;                              -- banner text row
    t_gr : unsigned(3 downto 0);
    t_end : natural range 0 to 1023;               -- text columns c < t_end
    codes : code_arr;
  end record;

  constant LZ : lregs_t := (g_on => (others => '0'), s_on => (others => '0'),
                            g_base => (others => (others => '0')),
                            s_base => (others => (others => '0')),
                            g_col => (others => (others => '0')), lab_on => '0', lab_gr => 0,
                            p_on => '0', p_lo => 0, p_hi => 0, e_lo => 0, e_hi => 0, p_rim => '0',
                            p_body => (others => '0'), p_rimc => (others => '0'), t_on => '0',
                            t_gr => (others => '0'), t_end => 0, codes => (others => (others => '0')));

  signal nx, cu : lregs_t := LZ;

  signal n_re0, n_re1, b_re : std_logic := '0';
  signal n_ra0, n_ra1 : unsigned(12 downto 0) := (others => '0');
  signal b_ra : unsigned(13 downto 0) := (others => '0');
  signal n_rd0, n_rd1, b_rd : std_logic_vector(1 downto 0);

  -- per-stage flags carried to the colour mux (S4)
  type flags_t is record
    g, s, lab, p_in, p_edge, t : std_logic;
    gcol, pcol : c12_t;
  end record;
  constant FZ : flags_t := (g => '0', s => '0', lab => '0', p_in => '0', p_edge => '0', t => '0',
                            gcol => (others => '0'), pcol => (others => '0'));
  type fpipe_t is array (1 to 4) of flags_t;
  signal fp : fpipe_t := (others => FZ);
  signal o_col : c12_t := (others => '0');
  signal o_on : std_logic := '0';
begin
  assert G_NUM_W = 24 and G_NUM_H = 32 and G_HUD_BANNER_CELL = 32 and G_BF = 16
    report "gpu_face: the ROM layouts" severity failure;

  u_num : entity work.gpu_mem_num generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => n_re0, ra0 => n_ra0, rd0 => n_rd0,
              re1 => n_re1, ra1 => n_ra1, rd1 => n_rd1);
  u_bf : entity work.gpu_mem_bfont generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => b_re, ra0 => b_ra, rd0 => b_rd);

  process (clk)
    variable y, r, rs, lr, pr : integer;
    variable v : unsigned(15 downto 0);
    variable d : unsigned(3 downto 0);
    variable lead : boolean;
    variable over : std_logic;
    variable n : lregs_t;
    variable bi, nb, x1, i2 : natural;
    variable fl : flags_t;
    variable x : natural range 0 to 2047;
    variable c : integer;
    variable g : natural range 0 to 4;
    variable hit : boolean;
    variable cu6, cu10 : unsigned(9 downto 0);
    variable bit : natural range 0 to 7;
    variable rowbits : unsigned(7 downto 0);
    variable cc : c12_t;
    variable hon : std_logic;
  begin
    if rising_edge(clk) then
      -- -------------------------------------------------------- line setup
      if la_col = H_ACTIVE then
        if la_row = V_TOTAL - 1 then y := 0; else y := to_integer(la_row) + 1; end if;
        n := LZ;
        r := y - G_HUD_NUM_Y0;
        rs := r - G_HUD_NUM_SHADOW;
        over := vw.overspeed;
        for i in 0 to NC - 1 loop
          -- the cell's digit: distance nibbles 3..0, speed nibbles 2..0; leading zeros blank
          if i < 4 then
            v := vw.dist_bcd;
            d := v(4 * (3 - i) + 3 downto 4 * (3 - i));
          else
            v := resize(vw.speed_bcd, 16);
            d := v(4 * (6 - i) + 3 downto 4 * (6 - i));
          end if;
          if i = 0 or i = 4 then lead := true; end if;
          if lead and d = 0 and i /= 3 and i /= 6 then
            null;                                        -- blank
          else
            lead := false;
            if r >= 0 and r < G_NUM_H then
              n.g_on(i) := '1';
              n.g_base(i) := resize(shift_left(resize(d, 13), 9) + shift_left(resize(d, 13), 8)
                                    + shift_left(to_unsigned(r, 13), 4)
                                    + shift_left(to_unsigned(r, 13), 3), 13);
              if i >= 4 and over = '1' then
                n.g_col(i) := to_unsigned(G_HUD_FACE_OVER(r), 12);
              else
                n.g_col(i) := to_unsigned(G_HUD_FACE(r), 12);
              end if;
            end if;
            if rs >= 0 and rs < G_NUM_H then
              n.s_on(i) := '1';
              n.s_base(i) := resize(shift_left(resize(d, 13), 9) + shift_left(resize(d, 13), 8)
                                    + shift_left(to_unsigned(rs, 13), 4)
                                    + shift_left(to_unsigned(rs, 13), 3), 13);
            end if;
          end if;
        end loop;
        lr := y - G_HUD_LABEL_Y0;
        if lr >= 0 and lr < 16 then
          n.lab_on := '1';
          n.lab_gr := to_integer(shift_right(to_unsigned(lr, 5), 1));
        end if;
        pr := y - G_HUD_PILL_Y0;
        bi := banner_t'pos(vw.banner);
        nb := G_HUD_BANNER(bi, 0);
        if pr >= 0 and pr < G_PILL_H and nb > 0 and
           (G_HUD_BANNER(bi, 1) = 0 or vw.frame_ctr(2) = '1') then
          x1 := G_HUD_PILL_X0 + nb * G_HUD_BANNER_CELL + 2 * G_HUD_PILL_PAD;
          i2 := G_HUD_PILL_CAP2(pr);
          n.p_on := '1';
          n.p_lo := G_HUD_PILL_X0 + G_PILL_CAP(pr);
          n.p_hi := x1 - G_PILL_CAP(pr);
          n.e_lo := G_HUD_PILL_X0 + i2 + 2;
          n.e_hi := x1 - i2 - 2;
          if pr < 2 or pr >= G_PILL_H - 2 then n.p_rim := '1'; end if;
          if pr < G_HUD_PILL_GLOSS_ROWS then
            n.p_body := to_unsigned(G_HUD_BANNER(bi, 3), 12);
          else
            n.p_body := to_unsigned(G_HUD_BANNER(bi, 2), 12);
          end if;
          n.p_rimc := to_unsigned(G_HUD_BANNER(bi, 4), 12);
          if pr >= 8 and pr < 8 + 2 * G_BF then
            n.t_on := '1';
            n.t_gr := resize(shift_right(to_unsigned(pr - 8, 6), 1), 4);
          end if;
          n.t_end := nb * G_HUD_BANNER_CELL;
          for k in 0 to NB - 1 loop
            n.codes(k) := to_unsigned(G_HUD_BANNER_CODES(bi, k), 6);
          end loop;
        end if;
        nx <= n;
      end if;
      if la_col = H_TOTAL - 1 then
        cu <= nx;
      end if;

      -- -------------------------------------------------------- S0: addresses and flags
      fl := FZ;
      n_re0 <= '0'; n_re1 <= '0'; b_re <= '0';
      if la_col < H_ACTIVE then
        x := to_integer(la_col);
        for i in 0 to NC - 1 loop
          c := x - cell_x0(i);
          if c >= 0 and c < NUM_ROW_W and cu.g_on(i) = '1' then
            fl.g := '1';
            fl.gcol := cu.g_col(i);
            n_re0 <= '1';
            n_ra0 <= cu.g_base(i) + to_unsigned(c, 13);
          end if;
          c := x - cell_x0(i) - G_HUD_NUM_SHADOW;
          if c >= 0 and c < NUM_ROW_W and cu.s_on(i) = '1' then
            fl.s := '1';
            n_re1 <= '1';
            n_ra1 <= cu.s_base(i) + to_unsigned(c, 13);
          end if;
        end loop;
        if cu.lab_on = '1' then
          hit := false;
          g := 0;
          c := x - G_HUD_DIST_LABEL_X0;
          if c >= 0 and c < 16 then
            hit := true;
          else
            c := x - G_HUD_SPEED_LABEL_X0;
            if c >= 0 and c < 64 then
              hit := true;
              cu6 := to_unsigned(c, 10);
              g := 1 + to_integer(cu6(5 downto 4));
            end if;
          end if;
          if hit then
            cu6 := to_unsigned(c, 10);
            bit := 7 - to_integer(cu6(3 downto 1));
            rowbits := to_unsigned(G_HUD_LABEL_ROWS(g, cu.lab_gr), 8);
            fl.lab := rowbits(bit);
          end if;
        end if;
        if cu.p_on = '1' then
          if x >= cu.p_lo and x < cu.p_hi then
            fl.p_in := '1';
            if x < cu.e_lo or x >= cu.e_hi or cu.p_rim = '1' then
              fl.p_edge := '1';
              fl.pcol := cu.p_rimc;
            else
              fl.pcol := cu.p_body;
            end if;
          end if;
          c := x - G_HUD_PILL_X0 - G_HUD_PILL_PAD;
          if cu.t_on = '1' and c >= 0 and c < cu.t_end then
            fl.t := '1';
            b_re <= '1';
            cu10 := to_unsigned(c, 10);
            b_ra <= shift_left(resize(cu.codes(to_integer(cu10(9 downto 5))), 14), 8)
                    + shift_left(resize(cu.t_gr, 14), 4) + resize(cu10(4 downto 1), 14);
          end if;
        end if;
      end if;
      fp(1) <= fl;
      fp(2 to 4) <= fp(1 to 3);

      -- -------------------------------------------------------- S4: the colour mux
      fl := fp(4);
      hon := '0';
      cc := (others => '0');
      if fl.s = '1' and n_rd1 /= "00" then
        hon := '1'; cc := to_unsigned(G_HUD_COL_SHADOW, 12);
      end if;
      if fl.g = '1' then
        case n_rd0 is
          when "01" => hon := '1'; cc := to_unsigned(G_HUD_COL_OUTLINE, 12);
          when "10" => hon := '1'; cc := fl.gcol;
          when "11" => hon := '1'; cc := to_unsigned(G_HUD_COL_HIGHLIGHT, 12);
          when others => null;
        end case;
      end if;
      if fl.lab = '1' then
        hon := '1'; cc := to_unsigned(G_HUD_COL_LABEL, 12);
      end if;
      if fl.p_in = '1' then
        hon := '1'; cc := fl.pcol;
      end if;
      if fl.t = '1' then
        case b_rd is
          when "01" => hon := '1'; cc := to_unsigned(G_HUD_COL_OUTLINE, 12);
          when "10" => hon := '1'; cc := to_unsigned(4095, 12);
          when others => null;
        end case;
      end if;
      o_on <= hon;
      o_col <= cc;
    end if;
  end process;

  face <= o_col;
  face_on <= o_on;
end architecture;
