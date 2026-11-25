-- gpu_pixel: the 16-stage pixel pipeline, one pixel a cycle, no stall (architecture
-- §7b; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals raster.draw from the accumulators on: raster.attributes (>> GRAD_FRAC, clamp
-- to the vertices' range, iw >= 1), units.depth_code, the depth test (nearer wins, a
-- tie keeps the first drawn), raster.texcoords (units.pixel_reciprocal and the two
-- multiplies), raster.sample (bilinear 4-tap, or nearest with index 0 dropped for a
-- cut-out texture), the emissive path, shade, fog (solid fog written as FOG_RGB12),
-- units.dither and units.pack12. Boundary: the buffer write (fw_*), with the colour
-- and the depth code the twin's Buffers get, in the same order.
--
-- Stage k is the cycle k after the pixel left gpu_raster (S0):
--   S1  a = acc >> 12 clamped; buffer address; depth read and reciprocal ROM read issued
--   S2  depth code; S4  old depth and reciprocal arrive: win = code > old;
--   S4..S6  u/w * rec and v/w * rec (gpu_mul); S7  >> (e + 4): u, v (12.4 texels)
--   S8  >> lod, bilinear offset, texel indices, wrap; texel ROM reads issued
--   S11 texel indices arrive: palette (16 registers); S12, S13  bilinear lerps
--   S14 shade (or the emissive colour); S15 fog, dither, pack; S16 write
-- The write is in cycle S16, so a triangle's last pixel is written in the last of
-- the 16 drain cycles COST charges. Inside a triangle no address repeats; between
-- triangles the drain and setup lie between a write and the next depth read.
-- Before a triangle, load latches its constants and reads its 16 palette entries
-- (two a cycle; ready 14 cycles after load, inside setup's 52).
-- Longest-path candidate (Stage 1b draft H2a, the buffer fan-in and the depth read):
-- the old depth leaves gpu_mem_fb through its lane-select register (dr_data is a
-- register), and the compare against it is registered here in win5 before any use.
-- H2b: the 56-bit accumulator's shift and clamp is registered in S1 (a_iw, a_uw,
-- a_vw); its add is in gpu_raster.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_pixel is
  generic (G_FLAT : boolean := false);
  port (
    clk    : in  std_logic;
    rst    : in  std_logic := '0';     -- one reset for every block (arch. §1 rule 2)
    -- per triangle
    load   : in  std_logic;
    pc_in  : in  pconst_t;
    ready  : out std_logic;
    dither : in  unsigned(1 downto 0);        -- 0 bayer4, 1 bayer2, 2 none (consts.DITHERS)
    -- the pixel stream from gpu_raster
    px_v   : in  std_logic;
    px_x   : in  unsigned(8 downto 0);
    px_y   : in  row_t;
    px_acc : in  acc3_t;
    -- the depth buffer's read port (gpu_fb), data G_MEM_LAT cycles after the address
    dr_en   : out std_logic;
    dr_addr : out faddr_t;
    dr_data : in  depth_t;
    -- the buffer write
    fw_en     : out std_logic;
    fw_addr   : out faddr_t;
    fw_colour : out c12_t;
    fw_depth  : out depth_t
  );
end entity;

architecture rtl of gpu_pixel is
  subtype c6_t is natural range 0 to 63;
  type rgb_t is array (0 to 2) of c6_t;
  type pal_t is array (0 to 15) of std_logic_vector(17 downto 0);
  subtype tidx_t is unsigned(15 downto 0);          -- texel bank word
  subtype prod_t is signed(G_UW_BITS + G_REC_PIX_BITS downto 0);
  subtype tc_t is signed(prod_t'length - 1 downto 0);

  -- triangle constants
  signal pc : pconst_t := PCONST_ZERO;
  signal lwl : natural range 0 to 7 := 0;           -- log2 level width, height
  signal wmask, hmask : unsigned(6 downto 0) := (others => '0');
  signal be, bo : tidx_t := (others => '0');
  signal pal : pal_t := (others => (others => '0'));
  signal lcnt : natural range 0 to 15 := 15;
  signal rdy : std_logic := '1';

  -- ROM ports
  signal pal_re : std_logic := '0';
  signal pal_a0, pal_a1 : unsigned(9 downto 0) := (others => '0');
  signal pal_d0, pal_d1 : std_logic_vector(17 downto 0);
  signal rec_a : unsigned(10 downto 0);
  signal rec_d : std_logic_vector(17 downto 0);
  signal te_a0, te_a1, to_a0, to_a1 : tidx_t := (others => '0');
  signal te_d0, te_d1, to_d0, to_d1 : std_logic_vector(3 downto 0);

  -- per-stage registers (index = stage)
  type vbits_t is array (1 to 16) of std_logic;
  signal v : vbits_t := (others => '0');
  type addr_a is array (1 to 16) of faddr_t;
  signal addr : addr_a := (others => (others => '0'));
  type code_a is array (2 to 16) of depth_t;
  signal code : code_a := (others => (others => '0'));
  type b2_a is array (1 to 15) of unsigned(1 downto 0);
  signal dx, dy : b2_a := (others => (others => '0'));
  signal a_iw : iw_t := (others => '0');
  type uw_a is array (1 to 4) of uw_t;
  signal a_uw, a_vw : uw_a := (others => (others => '0'));
  type e_a is array (2 to 6) of natural range 0 to 31;
  signal ee : e_a := (others => 0);
  type w_a is array (5 to 16) of std_logic;
  signal win : w_a := (others => '0');
  signal mul_b : signed(G_REC_PIX_BITS downto 0);
  signal pu, pv : prod_t;
  signal u7, v7 : tc_t := (others => '0');
  -- S8: texel coordinates
  signal u0, u1, v0, v1 : unsigned(6 downto 0) := (others => '0');
  type f_a is array (8 to 13) of natural range 0 to 7;
  signal fu, fv : f_a := (others => 0);
  type s_a is array (9 to 11) of std_logic;
  signal swp : s_a := (others => '0');               -- row v0 is in the odd bank
  -- S12 .. S16
  signal ca, cb, cc, cd : rgb_t := (others => 0);
  signal top, bot : rgb_t := (others => 0);
  signal col : rgb_t := (others => 0);
  signal csh : rgb_t := (others => 0);
  type k_a is array (12 to 16) of std_logic;
  signal keep : k_a := (others => '1');
  signal emit_rgb : c12_t := (others => '0');
  signal rgb16 : c12_t := (others => '0');
  -- the small products (texel lerp 6 x 4 bits, shade 6 x 5, fog lerp) are LUT
  -- multiplies, kept out of the DSP48E1s (ruling R71; resources.DSP_BY_FILE counts
  -- only u_mu and u_mv here)
  attribute use_dsp : string;
  attribute use_dsp of top : signal is "no";
  attribute use_dsp of bot : signal is "no";
  attribute use_dsp of col : signal is "no";
  attribute use_dsp of csh : signal is "no";
  attribute use_dsp of rgb16 : signal is "no";

  function lerp(a, b : integer; f : natural; bits : natural) return integer is
  begin
    -- a + (((b - a) * f) >> bits), arithmetic (floor) shift
    return a + to_integer(shift_right(to_signed((b - a) * f, 16), bits));
  end function;

  function chan(w : std_logic_vector(17 downto 0); k : natural) return c6_t is
  begin
    return to_integer(unsigned(w(17 - 6 * k downto 12 - 6 * k)));
  end function;

  function pack12(r, g, b : natural) return c12_t is
    variable o : c12_t := to_unsigned(r, 4) & to_unsigned(g, 4) & to_unsigned(b, 4);
  begin
    if to_integer(o) = G_KEY then
      return to_unsigned(G_KEY_SUBST, 12);
    end if;
    return o;
  end function;

  function clamp_s(a : signed; lo, hi : signed) return signed is
  begin
    if a < lo then return lo; end if;
    if a > hi then return hi; end if;
    return a;
  end function;
begin
  assert G_IW_BITS + 1 <= 31 report "gpu_pixel: widths" severity failure;

  -- ---------------------------------------------------------------- ROMs
  u_pal : entity work.gpu_mem_pal generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => pal_re, ra0 => pal_a0, rd0 => pal_d0,
              re1 => pal_re, ra1 => pal_a1, rd1 => pal_d1);
  u_rec : entity work.gpu_mem_rec generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => v(1), ra0 => rec_a, rd0 => rec_d);
  u_texe : entity work.gpu_mem_texe generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => v(8), ra0 => te_a0, rd0 => te_d0,
              re1 => v(8), ra1 => te_a1, rd1 => te_d1);
  u_texo : entity work.gpu_mem_texo generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => v(8), ra0 => to_a0, rd0 => to_d0,
              re1 => v(8), ra1 => to_a1, rd1 => to_d1);

  -- S4: u/w * rec, v/w * rec (rec >= 2^17, unsigned: a zero sign bit)
  mul_b <= signed('0' & rec_d);
  u_mu : entity work.gpu_mul generic map (AW => G_UW_BITS, BW => G_REC_PIX_BITS + 1, LAT => 2)
    port map (clk => clk, en => '1', a => a_uw(4), b => mul_b, p => pu);
  u_mv : entity work.gpu_mul generic map (AW => G_UW_BITS, BW => G_REC_PIX_BITS + 1, LAT => 2)
    port map (clk => clk, en => '1', a => a_vw(4), b => mul_b, p => pv);

  -- ROM addresses from stage registers
  process (a_iw)
    variable idx : unsigned(10 downto 0);
    variable e : natural;
  begin
    rec_index(a_iw, idx, e);
    rec_a <= idx;
  end process;

  process (u0, u1, v0, v1, swp, lwl, be, bo, pc)
    variable re_row, ro_row : unsigned(6 downto 0);
    variable rbe, rbo : tidx_t;
  begin
    -- the even bank reads the even one of rows v0, v1 (a one-row level: both banks
    -- hold row 0, and the odd bank reads it at its base); cut-out: row v0 only
    if v0(0) = '0' then
      re_row := v0; ro_row := v1;
    else
      re_row := v1; ro_row := v0;
    end if;
    rbe := be + shift_left(resize(re_row(6 downto 1), 16), lwl);
    rbo := bo + shift_left(resize(ro_row(6 downto 1), 16), lwl);
    te_a0 <= rbe + u0; te_a1 <= rbe + u1;
    to_a0 <= rbo + u0; to_a1 <= rbo + u1;
  end process;

  dr_en <= v(1);
  dr_addr <= addr(1);
  ready <= rdy;

  -- ---------------------------------------------------------------- pipeline
  process (clk)
    variable a44 : signed(G_ACC_BITS - G_GRAD_FRAC - 1 downto 0);
    variable ai : signed(G_ACC_BITS - G_GRAD_FRAC - 1 downto 0);
    variable idx : unsigned(10 downto 0);
    variable e : natural;
    variable lod : natural range 0 to 7;
    variable ul, vl, us, vs, iu, iv : tc_t;
    variable lvl : natural range 0 to 7;
    variable ia, ib, ic, id : natural range 0 to 15;
    variable c : rgb_t;
    variable f, t : natural;
    variable q : rgb_t;
    variable fogv : natural range 0 to 15;
  begin
    if rising_edge(clk) then
      -- ---------------------------------------------------- triangle load
      pal_re <= '0';
      if load = '1' then
        pc <= pc_in;
        lvl := to_integer(pc_in.lod);
        lwl <= G_TEX_LW(to_integer(pc_in.tex)) - lvl;
        wmask <= to_unsigned(2 ** (G_TEX_LW(to_integer(pc_in.tex)) - lvl) - 1, 7);
        hmask <= to_unsigned(2 ** (G_TEX_LH(to_integer(pc_in.tex)) - lvl) - 1, 7);
        be <= to_unsigned(G_TEX_BASE_E(to_integer(pc_in.tex), lvl), 16);
        bo <= to_unsigned(G_TEX_BASE_O(to_integer(pc_in.tex), lvl), 16);
        lcnt <= 0;
        rdy <= '0';
      elsif lcnt < 15 then
        lcnt <= lcnt + 1;
      end if;
      -- palette: entries 2k, 2k + 1 read at lcnt = k (k < 8), arriving 3 cycles later
      if lcnt < 8 then
        pal_re <= '1';
        pal_a0 <= resize(shift_left(resize(pc.tex, 10), 4) + to_unsigned(2 * lcnt, 10), 10);
        pal_a1 <= resize(shift_left(resize(pc.tex, 10), 4) + to_unsigned(2 * lcnt + 1, 10), 10);
      end if;
      if lcnt >= 4 and lcnt < 12 then
        pal(2 * (lcnt - 4)) <= pal_d0;
        pal(2 * (lcnt - 4) + 1) <= pal_d1;
      end if;
      if lcnt = 12 then
        rdy <= '1';
      end if;

      -- ---------------------------------------------------- S1
      v(1) <= px_v;
      addr(1) <= faddr(to_integer(px_x), to_integer(px_y));
      dx(1) <= px_x(1 downto 0);
      dy(1) <= px_y(1 downto 0);
      a44 := resize(shift_right(px_acc(0), G_GRAD_FRAC), a44'length);
      ai := clamp_s(a44, signed(resize(pc.lo_iw, a44'length)), signed(resize(pc.hi_iw, a44'length)));
      if ai < 1 then ai := to_signed(1, ai'length); end if;
      a_iw <= unsigned(ai(G_IW_BITS - 1 downto 0));
      a44 := resize(shift_right(px_acc(1), G_GRAD_FRAC), a44'length);
      a_uw(1) <= resize(clamp_s(a44, resize(pc.lo_uw, a44'length), resize(pc.hi_uw, a44'length)),
                        G_UW_BITS);
      a44 := resize(shift_right(px_acc(2), G_GRAD_FRAC), a44'length);
      a_vw(1) <= resize(clamp_s(a44, resize(pc.lo_vw, a44'length), resize(pc.hi_vw, a44'length)),
                        G_UW_BITS);

      -- ---------------------------------------------------- S2
      for k in 2 to 16 loop
        v(k) <= v(k - 1);
        addr(k) <= addr(k - 1);
      end loop;
      for k in 2 to 15 loop
        dx(k) <= dx(k - 1);
        dy(k) <= dy(k - 1);
      end loop;
      code(2) <= depth_code(a_iw, to_integer(pc.s));
      for k in 3 to 16 loop
        code(k) <= code(k - 1);
      end loop;
      rec_index(a_iw, idx, e);
      ee(2) <= e;
      for k in 3 to 6 loop
        ee(k) <= ee(k - 1);
      end loop;
      for k in 2 to 4 loop
        a_uw(k) <= a_uw(k - 1);
        a_vw(k) <= a_vw(k - 1);
      end loop;

      -- ---------------------------------------------------- S5: the depth test
      if code(4) > dr_data then win(5) <= '1'; else win(5) <= '0'; end if;
      for k in 6 to 16 loop
        win(k) <= win(k - 1);
      end loop;

      -- ---------------------------------------------------- S7: u, v
      u7 <= shift_right(resize(pu, tc_t'length), ee(6) + G_SUB_BITS);
      v7 <= shift_right(resize(pv, tc_t'length), ee(6) + G_SUB_BITS);

      -- ---------------------------------------------------- S8: texel coordinates
      lod := to_integer(pc.lod);
      ul := shift_right(u7, lod);
      vl := shift_right(v7, lod);
      if pc.cut = '1' then
        iu := shift_right(ul, G_SUB_BITS);
        iv := shift_right(vl, G_SUB_BITS);
        fu(8) <= 0;
        fv(8) <= 0;
      else
        us := ul - 2 ** (G_SUB_BITS - 1);
        vs := vl - 2 ** (G_SUB_BITS - 1);
        iu := shift_right(us, G_SUB_BITS);
        iv := shift_right(vs, G_SUB_BITS);
        fu(8) <= to_integer(unsigned(us(3 downto 1)));
        fv(8) <= to_integer(unsigned(vs(3 downto 1)));
      end if;
      u0 <= unsigned(iu(6 downto 0)) and wmask;
      u1 <= unsigned(iu(6 downto 0) + 1) and wmask;
      v0 <= unsigned(iv(6 downto 0)) and hmask;
      v1 <= unsigned(iv(6 downto 0) + 1) and hmask;
      for k in 9 to 13 loop
        fu(k) <= fu(k - 1);
        fv(k) <= fv(k - 1);
      end loop;
      -- (S8's addresses are issued from u0 .. v1 by the process above)
      swp(9) <= v0(0);
      swp(10) <= swp(9);
      swp(11) <= swp(10);

      -- ---------------------------------------------------- S12: palette
      if swp(11) = '0' then
        ia := to_integer(unsigned(te_d0)); ib := to_integer(unsigned(te_d1));
        ic := to_integer(unsigned(to_d0)); id := to_integer(unsigned(to_d1));
      else
        ia := to_integer(unsigned(to_d0)); ib := to_integer(unsigned(to_d1));
        ic := to_integer(unsigned(te_d0)); id := to_integer(unsigned(te_d1));
      end if;
      for k in 0 to 2 loop
        ca(k) <= chan(pal(ia), k); cb(k) <= chan(pal(ib), k);
        cc(k) <= chan(pal(ic), k); cd(k) <= chan(pal(id), k);
      end loop;
      if pc.cut = '1' and ia = 0 then keep(12) <= '0'; else keep(12) <= '1'; end if;
      for k in 13 to 16 loop
        keep(k) <= keep(k - 1);
      end loop;

      -- ---------------------------------------------------- S13, S14: bilinear
      for k in 0 to 2 loop
        top(k) <= lerp(ca(k), cb(k), fu(12), G_TEX_FRAC_BITS);
        bot(k) <= lerp(cc(k), cd(k), fu(12), G_TEX_FRAC_BITS);
      end loop;
      for k in 0 to 2 loop
        col(k) <= lerp(top(k), bot(k), fv(13), G_TEX_FRAC_BITS);
      end loop;

      -- ---------------------------------------------------- S15: shade, emissive
      for k in 0 to 2 loop
        csh(k) <= to_integer(shift_right(to_unsigned(col(k) * (to_integer(pc.shade) + 1), 11),
                                         G_SHADE_BITS));
      end loop;
      emit_rgb <= pack12(to_integer(shift_right(to_unsigned(col(0), 6), 2)),
                         to_integer(shift_right(to_unsigned(col(1), 6), 2)),
                         to_integer(shift_right(to_unsigned(col(2), 6), 2)));

      -- ---------------------------------------------------- S16: fog, dither, pack
      fogv := G_FOG(to_integer(shift_right(code(15), G_FOG_INDEX_SHIFT)));
      case to_integer(dither) is
        when 0 => t := to_integer(shift_right(to_unsigned(
                    G_BAYER4(to_integer(dy(15)), to_integer(dx(15))), 4), 2));
        when 1 => t := G_BAYER2(to_integer(dy(15)(0 downto 0)), to_integer(dx(15)(0 downto 0)));
        when others => t := 2;
      end case;
      for k in 0 to 2 loop
        c(k) := lerp(csh(k), G_HAZE(k), fogv, G_FOG_BITS);
        f := to_integer(shift_right(to_unsigned(c(k) + t, 8), 2));
        if f > 15 then f := 15; end if;
        q(k) := f;
      end loop;
      if pc.emit = '1' then
        rgb16 <= emit_rgb;
      elsif fogv = G_FOG_SOLID then
        rgb16 <= to_unsigned(G_FOG_RGB12, 12);
      else
        rgb16 <= pack12(q(0), q(1), q(2));
      end if;
      -- reset (ruling R71: one reset for every block): back to idle, nothing of the
      -- old job runs on
      if rst = '1' then
        v <= (others => '0');
      end if;
    end if;
  end process;

  -- S16: the write
  fw_en <= v(16) and win(16) and keep(16);
  fw_addr <= addr(16);
  fw_colour <= rgb16;
  fw_depth <= code(16);
end architecture;
