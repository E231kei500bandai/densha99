-- gpu_setup: triangle setup in 52 cycles (7 for a rejected triangle), seven restoring
-- dividers, three 25 x 36 and two 36 x 36 multipliers (architecture §7b; consts
-- SETUP_SCHEDULE; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals raster.setup (the reject tests, the u/v rebase, the 1/w normalising shift,
-- u/w and v/w, the area reciprocal, the six gradients with their saturation, lo/hi,
-- the mip level) and the start values raster.spans / raster.row_starts derive from
-- it (rows, the three edge DDAs from raster.edge_px, the left edge's row-start values
-- and steps, the column-0 walker). Boundary: rec (rrec_t) and pc (pconst_t) when done
-- is high and rjct is low; tests/vhdl/gpu1b_vec.raster_record builds the same
-- record from the twin's Setup, with zeros for an absent segment. norows: the
-- triangle has no row in the buffer (set up, but the rasteriser is not started).
--
-- Schedule (start is cycle 0). An operand set in cycle c gives its product in cycle
-- c + 3 on M1..M3 (25 x 36, gpu_mul LAT 2) and c + 4 on G1, G2 (36 x 36, LAT 3).
--   c0   the three vertices latched
--   c1   sort by (y, x), rows, edge deltas, the rebase and the 1/w shift (registered);
--        M: area2's two products
--   c2, c3  M: the three edges' start numerators (six); G: the 2 mip products (c2),
--        the four 1/w cross products (c3, c4)
--   c4   area2, the reject tests; M: u * iw.  c5: |area2| normalised; M: v * iw;
--        the area reciprocal's divider starts in c6
--   c6   reject: done (7 cycles); else the six edge dividers' operands, started in c7
--        (q0 and the step of each edge, 21 quotient bits)
--   c8 .. c10  M: the 8 u/w and v/w cross products; c14 the six gradients' numerators
--   c15  gpu_pixel is loaded (constants and palette; ready 14 cycles later)
--   c29  the area reciprocal and the edge quotients (sign-corrected)
--   c29 .. c31  M, G: |g| x ra in two 24-bit halves, 12 products; c36 combined,
--        c37 shifted, signed and saturated
--   c38 .. c42  21 row-start products (M: the y offsets and the steps; G: the x
--        offsets); c47 the sums; done in c51
-- Longest-path candidates (Stage 1b draft H2c): G1/G2 products are registered twice
-- in gpu_mul (LAT 3) and once more in prod registers here before the row-start adds;
-- the |g| x ra halves are combined (70-bit add) in c36 and shifted in c37, each into
-- a register; the 46-bit numerators are registered (dn, c6) before the dividers.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_setup is
  port (
    clk    : in  std_logic;
    start  : in  std_logic;
    vin    : in  vtx3_t;                     -- sx, sy, rz, u, v of the three vertices
    tex    : in  unsigned(5 downto 0);
    shade  : in  unsigned(3 downto 0);
    flags  : in  unsigned(3 downto 0);
    done   : out std_logic;
    rjct   : out std_logic;
    norows : out std_logic;
    rec    : out rrec_t;
    pc     : out pconst_t;
    p_load : out std_logic                   -- load gpu_pixel (c15, accepted only)
  );
end entity;

architecture rtl of gpu_setup is
  subtype s22_t is signed(G_SCREEN_BITS downto 0);
  constant NB : natural := 2 * G_SCREEN_BITS + 4;                 -- 46: edge numerators
  subtype w_t is signed(NB downto 0);
  type s3_t is array (0 to 2) of scr_t;
  type rz3_t is array (0 to 2) of rz_t;
  type uv3_t is array (0 to 2) of uv_t;
  type d3_t is array (0 to 2) of s22_t;
  type iw3_t is array (0 to 2) of iw_t;
  type us3_t is array (0 to 2) of signed(G_UREL_BITS - 1 downto 0);
  type uw3_t is array (0 to 2) of uw_t;

  signal c : natural range 0 to 63 := 63;
  -- c0
  signal vx, vy : s3_t := (others => (others => '0'));
  signal vrz : rz3_t := (others => (others => '0'));
  signal vu, vv : uv3_t := (others => (others => '0'));
  signal r_tex : unsigned(5 downto 0) := (others => '0');
  signal r_shade, r_flags : unsigned(3 downto 0) := (others => '0');
  -- c1
  signal ax, ay, bx, by : scr_t := (others => '0');               -- sorted A, B
  signal par : std_logic := '0';                                  -- odd sort permutation
  signal first, mid, fin : integer range -2 ** 20 to 2 ** 20 := 0;
  signal edx, edy : d3_t := (others => (others => '0'));          -- L = A -> C, S1 = A -> B, S2 = B -> C
  signal evalid : std_logic_vector(0 to 2) := "000";
  signal dx01, dy01, dx02, dy02 : s22_t := (others => '0');       -- v1 - v0, v2 - v0
  signal s_sh : natural range 0 to 20 := 0;
  signal iw : iw3_t := (others => (others => '0'));
  signal us, vs : us3_t := (others => (others => '0'));
  signal bbox_off : std_logic := '0';
  -- c4, c5
  signal area2 : signed(2 * G_SCREEN_BITS + 3 downto 0) := (others => '0');
  signal rej : std_logic := '0';
  signal aabs_e, ab_len : natural range 0 to 63 := 0;
  signal m20 : unsigned(19 downto 0) := (others => '0');
  -- multipliers
  constant MA_W : natural := 32;                                  -- see g_m below
  constant GB_W : natural := 29;
  type ma_t is array (1 to 3) of signed(35 downto 0);
  type mb_t is array (1 to 3) of signed(24 downto 0);
  type mp_t is array (1 to 3) of signed(60 downto 0);
  signal mA : ma_t := (others => (others => '0'));
  signal mB : mb_t := (others => (others => '0'));
  signal mP : mp_t;
  type ga_t is array (1 to 2) of signed(35 downto 0);
  type gp_t is array (1 to 2) of signed(71 downto 0);
  signal gA, gB : ga_t := (others => (others => '0'));
  signal gP : gp_t;
  -- held products
  type w3_t is array (0 to 2) of w_t;
  signal enum : w3_t := (others => (others => '0'));             -- L a, L b, S1 a
  signal uw, vw : uw3_t := (others => (others => '0'));
  type cp_t is array (0 to 11) of signed(60 downto 0);
  signal cp : cp_t := (others => (others => '0'));               -- gradient cross products
  signal cl0, cl1 : signed(60 downto 0) := (others => '0');      -- mip products
  signal lodv : natural range 0 to 7 := 0;
  -- dividers
  type dn_t is array (0 to 5) of unsigned(NB - 1 downto 0);
  type dd_t is array (0 to 5) of unsigned(24 downto 0);
  type dq_t is array (0 to 5) of unsigned(G_SCREEN_BITS - 1 downto 0);
  signal dn : dn_t := (others => (others => '0'));
  signal dd : dd_t := (others => (others => '1'));
  signal dneg : std_logic_vector(0 to 5) := (others => '0');
  signal dq : dq_t;
  signal dr : dd_t;
  signal ddone : std_logic_vector(0 to 5);
  signal d_st, ra_st : std_logic := '0';
  signal ra_n : unsigned(G_AREA_REC_NUM_LOG2 downto 0);
  signal ra_q : unsigned(G_AREA_REC_BITS - 1 downto 0);
  signal ra_r : unsigned(19 downto 0);
  signal ra_done : std_logic;
  signal ra : unsigned(G_AREA_REC_BITS - 1 downto 0) := (others => '0');
  type eq6_t is array (0 to 5) of eq_t;
  type er6_t is array (0 to 5) of er_t;
  signal eq : eq6_t := (others => (others => '0'));              -- L q0, L qs, S1 q0, S1 qs, S2 ..
  signal er : er6_t := (others => (others => '0'));
  -- gradients: 2k = gx (raster.setup's ga), 2k + 1 = gy (gb) of attribute k (iw, uw, vw)
  type g6_t is array (0 to 5) of signed(48 downto 0);
  signal graw : g6_t := (others => (others => '0'));
  type u6_t is array (0 to 5) of unsigned(47 downto 0);
  signal gabs : u6_t := (others => (others => '0'));
  type pl_t is array (0 to 5) of unsigned(70 downto 0);
  signal plo, phi, gsum : pl_t := (others => (others => '0'));
  type gs_t is array (0 to 5) of signed(31 downto 0);
  signal gr : gs_t := (others => (others => '0'));
  signal sh_g : natural range 0 to 63 := 0;
  -- row-start products, slot 7k + j - 1 for P1 .. P7 of attribute k
  type rp_t is array (0 to 20) of signed(71 downto 0);
  signal rp : rp_t := (others => (others => '0'));
  -- outputs
  signal r_rec : rrec_t := RREC_ZERO;
  signal r_pc : pconst_t := PCONST_ZERO;

  function ceil16(a : signed) return integer is
  begin
    return -to_integer(shift_right(-resize(a, a'length + 1), G_SUB_BITS));
  end function;
  function blen(a : unsigned) return natural is
  begin
    return bitlen(a, a'length);
  end function;
  function min3(a, b, d : unsigned) return unsigned is
  begin
    return minimum(a, minimum(b, d));
  end function;
  function max3(a, b, d : unsigned) return unsigned is
  begin
    return maximum(a, maximum(b, d));
  end function;
  function min3(a, b, d : signed) return signed is
  begin
    return minimum(a, minimum(b, d));
  end function;
  function max3(a, b, d : signed) return signed is
  begin
    return maximum(a, maximum(b, d));
  end function;
  -- the row-start products' second operands: xe 16 + 8 - x0, 8 - x0, row 16 + 8 - y0
  function xoff(xe : eq_t; x0 : scr_t) return signed is
  begin
    return shift_left(resize(xe, 36), G_SUB_BITS) + 8 - resize(x0, 36);
  end function;
  function x8(x0 : scr_t) return signed is
  begin
    return to_signed(8, 36) - resize(x0, 36);
  end function;
  function yoff(row : integer; y0 : scr_t) return signed is
  begin
    return to_signed(row * 16 + 8, 25) - resize(y0, 25);
  end function;
  -- an edge of the record (zeros when the segment has no row)
  function edge(q0 : eq_t; r0 : er_t; qs : eq_t; rs : er_t; dy : s22_t; valid : boolean)
    return edge_t is
    variable e : edge_t := (q => (others => '0'), r => (others => '0'), qs => (others => '0'),
                            rs => (others => '0'), d => (others => '0'));
  begin
    if valid then
      e.q := q0; e.r := r0; e.qs := qs; e.rs := rs;
      e.d := resize(unsigned(shift_left(resize(dy, er_t'length), G_SUB_BITS)), er_t'length);
    end if;
    return e;
  end function;
  function m25(a : s22_t) return signed is
  begin
    return resize(a, 25);
  end function;
  function m36(a : signed) return signed is
  begin
    return resize(a, 36);
  end function;
  function iwd(a, b : iw_t) return signed is              -- a - b
  begin
    return resize(signed('0' & a), 36) - resize(signed('0' & b), 36);
  end function;
begin
  g_div : for k in 0 to 5 generate
    u_d : entity work.gpu_div generic map (NB => NB, DB => 25, QB => G_SCREEN_BITS)
      port map (clk => clk, start => d_st, n => dn(k), d => dd(k), done => ddone(k),
                q => dq(k), r => dr(k));
  end generate;
  ra_n <= shift_left(to_unsigned(1, G_AREA_REC_NUM_LOG2 + 1), G_AREA_REC_NUM_LOG2);
  u_ra : entity work.gpu_div generic map (NB => G_AREA_REC_NUM_LOG2 + 1, DB => 20, QB => G_AREA_REC_BITS)
    port map (clk => clk, start => ra_st, n => ra_n, d => m20, done => ra_done, q => ra_q, r => ra_r);
  -- the multipliers at the operands' widths (ruling R71; resources.dsp_of: 36 bits
  -- would take a third slice). The registers stay 36 wide; each operand is narrowed
  -- at the port, and the range it must hold is asserted every cycle:
  --   mA (MA_W = 32): a gradient gr, |gr| <= GRAD_SAT = 2^30 (raster.setup saturates);
  --     ax - 8 (22 bits); uw / vw differences (UW_BITS + 1 = 24); yoff (25)
  --   gA (32): a gradient;  gB (GB_W = 29): xoff = xe * 16 + 8 - x0 with xe an eq_t
  --     (24 bits) and x0 a screen coordinate (21): |xoff| < 2^27 + 2^20 + 8; or x8 (22)
  -- The products are the same numbers (sign-extended back to the registers' widths).
  assert G_GRAD_SAT <= 2 ** (MA_W - 2) and G_UW_BITS + 1 <= MA_W and G_SCREEN_BITS + 8 <= GB_W
    report "gpu_setup: the multiplier widths no longer cover the operands" severity failure;
  g_m : for k in 1 to 3 generate
    signal a : signed(MA_W - 1 downto 0);
    signal p : signed(MA_W + 25 - 1 downto 0);
  begin
    a <= resize(mA(k), MA_W);
    u_m : entity work.gpu_mul generic map (AW => MA_W, BW => 25, LAT => 2)
      port map (clk => clk, en => '1', a => a, b => mB(k), p => p);
    mP(k) <= resize(p, mP(k)'length);
    process (clk)
    begin
      if rising_edge(clk) then
        assert resize(a, mA(k)'length) = mA(k)
          report "gpu_setup: a multiplier's A operand outside " & integer'image(MA_W) & " bits"
          severity failure;
      end if;
    end process;
  end generate;
  g_g : for k in 1 to 2 generate
    signal a : signed(MA_W - 1 downto 0);
    signal b : signed(GB_W - 1 downto 0);
    signal p : signed(MA_W + GB_W - 1 downto 0);
  begin
    a <= resize(gA(k), MA_W);
    b <= resize(gB(k), GB_W);
    u_g : entity work.gpu_mul generic map (AW => MA_W, BW => GB_W, LAT => 3)
      port map (clk => clk, en => '1', a => a, b => b, p => p);
    gP(k) <= resize(p, gP(k)'length);
    process (clk)
    begin
      if rising_edge(clk) then
        assert resize(a, gA(k)'length) = gA(k) and resize(b, gB(k)'length) = gB(k)
          report "gpu_setup: a gradient product's operand outside its width" severity failure;
      end if;
    end process;
  end generate;

  done <= '1' when (c = 6 and rej = '1') or c = 51 else '0';
  rjct <= rej;
  norows <= '1' when first >= fin else '0';
  rec <= r_rec;
  pc <= r_pc;
  p_load <= '1' when c = 15 and rej = '0' else '0';

  process (clk)
    type pt_t is record x, y : scr_t; end record;
    variable t, p0, p1, p2 : pt_t;
    variable pr : std_logic;
    variable lw, lh : natural;
    variable mn, ub : uv_t;
    variable rmax, rmin : rz_t;
    variable ss : natural;
    variable ar : signed(2 * G_SCREEN_BITS + 3 downto 0);
    variable aa : unsigned(2 * G_SCREEN_BITS + 3 downto 0);
    variable e : natural;
    variable n : w_t;
    variable q : eq_t;
    variable rr : er_t;
    variable mag : unsigned(70 downto 0);
    variable neg : boolean;
    variable ta : unsigned(39 downto 0);
    variable ld : integer;
    variable fi, mi, fn : integer;
    variable seg1 : natural range 0 to 1;
    variable has1, has2 : boolean;
    variable a0, gx, gy, e1, e2, st0, st2 : acc_t;
  begin
    if rising_edge(clk) then
      d_st <= '0';
      ra_st <= '0';
      if start = '1' then
        for i in 0 to 2 loop
          vx(i) <= vin(i).sx; vy(i) <= vin(i).sy; vrz(i) <= vin(i).rz;
          vu(i) <= vin(i).u; vv(i) <= vin(i).v;
        end loop;
        r_tex <= tex; r_shade <= shade; r_flags <= flags;
        rej <= '0';
        c <= 1;
      elsif c = 6 and rej = '1' then
        c <= 63;
      elsif c < 51 then
        c <= c + 1;
      elsif c = 51 then
        c <= 63;
      end if;

      for i in 1 to 3 loop mA(i) <= (others => '0'); mB(i) <= (others => '0'); end loop;
      for i in 1 to 2 loop gA(i) <= (others => '0'); gB(i) <= (others => '0'); end loop;

      -- E1: the left segment from row first, L when B is right of A -> C (b_right),
      -- else S1 if it has rows; E2: S2 for a short left edge, if it has rows.
      -- b_right: raster.spans' cross < 0, and cross = -sign(sort permutation) area2
      if (par = '0') = (area2 > 0) then
        seg1 := 0; has1 := true; has2 := false;
      else
        seg1 := 1; has1 := mid > first; has2 := fin > mid;
      end if;

      case c is
        when 1 =>
          p0 := (vx(0), vy(0)); p1 := (vx(1), vy(1)); p2 := (vx(2), vy(2));
          pr := '0';
          if p1.y < p0.y or (p1.y = p0.y and p1.x < p0.x) then t := p0; p0 := p1; p1 := t; pr := not pr; end if;
          if p2.y < p1.y or (p2.y = p1.y and p2.x < p1.x) then t := p1; p1 := p2; p2 := t; pr := not pr; end if;
          if p1.y < p0.y or (p1.y = p0.y and p1.x < p0.x) then t := p0; p0 := p1; p1 := t; pr := not pr; end if;
          ax <= p0.x; ay <= p0.y; bx <= p1.x; by <= p1.y;
          par <= pr;
          fi := ceil16(p0.y - 8); if fi < 0 then fi := 0; end if;
          fn := ceil16(p2.y - 8); if fn > G_BH then fn := G_BH; end if;
          mi := ceil16(p1.y - 8); if mi < fi then mi := fi; end if; if mi > fn then mi := fn; end if;
          first <= fi; mid <= mi; fin <= fn;
          edx(0) <= resize(p2.x, 22) - resize(p0.x, 22); edy(0) <= resize(p2.y, 22) - resize(p0.y, 22);
          edx(1) <= resize(p1.x, 22) - resize(p0.x, 22); edy(1) <= resize(p1.y, 22) - resize(p0.y, 22);
          edx(2) <= resize(p2.x, 22) - resize(p1.x, 22); edy(2) <= resize(p2.y, 22) - resize(p1.y, 22);
          if fi < fn then evalid(0) <= '1'; else evalid(0) <= '0'; end if;
          if fi < fn and mi > fi then evalid(1) <= '1'; else evalid(1) <= '0'; end if;
          if fi < fn and fn > mi then evalid(2) <= '1'; else evalid(2) <= '0'; end if;
          dx01 <= resize(vx(1), 22) - resize(vx(0), 22); dy01 <= resize(vy(1), 22) - resize(vy(0), 22);
          dx02 <= resize(vx(2), 22) - resize(vx(0), 22); dy02 <= resize(vy(2), 22) - resize(vy(0), 22);
          if (vx(0) < 0 and vx(1) < 0 and vx(2) < 0) or
             (vx(0) >= G_BW * 16 and vx(1) >= G_BW * 16 and vx(2) >= G_BW * 16) or
             (vy(0) < 0 and vy(1) < 0 and vy(2) < 0) or
             (vy(0) >= G_BH * 16 and vy(1) >= G_BH * 16 and vy(2) >= G_BH * 16) then
            bbox_off <= '1';
          else
            bbox_off <= '0';
          end if;
          -- rebase u, v by a multiple of the level-0 size (a bit select)
          lw := G_TEX_LW(to_integer(r_tex)) + G_SUB_BITS;
          lh := G_TEX_LH(to_integer(r_tex)) + G_SUB_BITS;
          mn := min3(vu(0), vu(1), vu(2));
          ub := shift_left(shift_right(mn, lw), lw);
          for i in 0 to 2 loop us(i) <= signed(vu(i) - ub); end loop;
          mn := min3(vv(0), vv(1), vv(2));
          ub := shift_left(shift_right(mn, lh), lh);
          for i in 0 to 2 loop vs(i) <= signed(vv(i) - ub); end loop;
          -- 1/w normalised: the largest vertex value into [2^19, 2^20)
          rmax := max3(vrz(0), vrz(1), vrz(2));
          rmin := min3(vrz(0), vrz(1), vrz(2));
          assert resize(rmax, 32) <= shift_left(resize(rmin, 32), G_DEPTH_RATIO_LOG2)
            report "gpu_setup: depth ratio over 2^DEPTH_RATIO_LOG2 in one triangle" severity error;
          ss := G_IW_BITS - blen(rmax);
          s_sh <= ss;
          for i in 0 to 2 loop iw(i) <= shift_left(vrz(i), ss); end loop;
          mA(1) <= resize(vx(1), 36) - resize(vx(0), 36); mB(1) <= resize(vy(2), 25) - resize(vy(0), 25);
          mA(2) <= resize(vx(2), 36) - resize(vx(0), 36); mB(2) <= resize(vy(1), 25) - resize(vy(0), 25);

        when 2 =>
          -- edge start numerators: (P.x - 8) dy and (16 row + 8 - P.y) dx
          mA(1) <= resize(ax, 36) - 8;                        mB(1) <= m25(edy(0));
          mA(2) <= m36(yoff(first, ay));                      mB(2) <= m25(edx(0));
          mA(3) <= resize(ax, 36) - 8;                        mB(3) <= m25(edy(1));
          -- the mip products
          gA(1) <= resize(us(1), 36) - resize(us(0), 36); gB(1) <= resize(vs(2), 36) - resize(vs(0), 36);
          gA(2) <= resize(us(2), 36) - resize(us(0), 36); gB(2) <= resize(vs(1), 36) - resize(vs(0), 36);

        when 3 =>
          mA(1) <= m36(yoff(first, ay));                      mB(1) <= m25(edx(1));
          mA(2) <= resize(bx, 36) - 8;                        mB(2) <= m25(edy(2));
          mA(3) <= m36(yoff(mid, by));                        mB(3) <= m25(edx(2));
          -- 1/w: ga = d1 dy02 - d2 dy01, gb = d2 dx01 - d1 dx02
          gA(1) <= iwd(iw(1), iw(0)); gB(1) <= resize(dy02, 36);
          gA(2) <= iwd(iw(2), iw(0)); gB(2) <= resize(dy01, 36);

        when 4 =>
          ar := resize(mP(1), ar'length) - resize(mP(2), ar'length);
          area2 <= ar;
          if ar = 0 or (ar < 0 and r_flags(0) = '0') or bbox_off = '1' then
            rej <= '1';
          end if;
          for i in 0 to 2 loop
            mA(i + 1) <= resize(us(i), 36); mB(i + 1) <= signed(resize(iw(i), 25));
          end loop;
          gA(1) <= iwd(iw(2), iw(0)); gB(1) <= resize(dx01, 36);
          gA(2) <= iwd(iw(1), iw(0)); gB(2) <= resize(dx02, 36);

        when 5 =>
          enum(0) <= resize(mP(1), NB + 1); enum(1) <= resize(mP(2), NB + 1);
          enum(2) <= resize(mP(3), NB + 1);
          -- |area2| normalised to a 20-bit mantissa
          aa := unsigned(abs(area2));
          e := maximum(blen(aa), 1) - 1;
          aabs_e <= e;
          ab_len <= blen(aa);
          if e >= 19 then
            m20 <= resize(shift_right(aa, e - 19), 20);
          else
            m20 <= resize(shift_left(aa, 19 - e), 20);
          end if;
          if rej = '0' then ra_st <= '1'; end if;
          for i in 0 to 2 loop
            mA(i + 1) <= resize(vs(i), 36); mB(i + 1) <= signed(resize(iw(i), 25));
          end loop;

        when 6 =>
          -- the edge dividers: floor((n0) / D) and floor((dx 16) / D), D = dy 16
          for k2 in 0 to 2 loop
            if k2 = 0 then n := enum(0) + enum(1);
            elsif k2 = 1 then n := enum(2) + resize(mP(1), NB + 1);
            else n := resize(mP(2), NB + 1) + resize(mP(3), NB + 1);
            end if;
            n := n + shift_left(resize(edy(k2), NB + 1), G_SUB_BITS) - 1;
            if evalid(k2) = '0' then n := (others => '0'); end if;
            if n < 0 then dneg(2 * k2) <= '1'; else dneg(2 * k2) <= '0'; end if;
            dn(2 * k2) <= resize(unsigned(abs(n)), NB);
            n := shift_left(resize(edx(k2), NB + 1), G_SUB_BITS);
            if evalid(k2) = '0' then n := (others => '0'); end if;
            if n < 0 then dneg(2 * k2 + 1) <= '1'; else dneg(2 * k2 + 1) <= '0'; end if;
            dn(2 * k2 + 1) <= resize(unsigned(abs(n)), NB);
            if evalid(k2) = '1' then
              dd(2 * k2) <= resize(unsigned(shift_left(edy(k2), G_SUB_BITS)), 25);
              dd(2 * k2 + 1) <= resize(unsigned(shift_left(edy(k2), G_SUB_BITS)), 25);
            else
              dd(2 * k2) <= to_unsigned(1, 25); dd(2 * k2 + 1) <= to_unsigned(1, 25);
            end if;
          end loop;
          d_st <= '1';
          cl0 <= resize(gP(1), 61); cl1 <= resize(gP(2), 61);

        when 7 =>
          for i in 0 to 2 loop
            uw(i) <= resize(shift_right(mP(i + 1), G_UW_SHIFT), G_UW_BITS);
          end loop;
          cp(0) <= resize(gP(1), 61); cp(1) <= resize(gP(2), 61);
          -- the mip level: (bitlen(ta) - bitlen(|area2|)) >> 1 (floor), clamped
          ta := resize(unsigned(abs(resize(cl0, 62) - resize(cl1, 62))), 40);
          ld := blen(ta) - ab_len;
          if ld < 0 then
            ld := 0;
          else
            ld := to_integer(shift_right(to_unsigned(ld, 8), 1));
          end if;
          if ld > G_TEX_NLEV(to_integer(r_tex)) - 1 then ld := G_TEX_NLEV(to_integer(r_tex)) - 1; end if;
          lodv <= ld;

        when 8 =>
          for i in 0 to 2 loop
            vw(i) <= resize(shift_right(mP(i + 1), G_UW_SHIFT), G_UW_BITS);
          end loop;
          cp(2) <= resize(gP(1), 61); cp(3) <= resize(gP(2), 61);
          mA(1) <= m36(uw(1)) - m36(uw(0)); mB(1) <= m25(dy02);
          mA(2) <= m36(uw(2)) - m36(uw(0)); mB(2) <= m25(dy01);
          mA(3) <= m36(uw(2)) - m36(uw(0)); mB(3) <= m25(dx01);

        when 9 =>
          mA(1) <= m36(uw(1)) - m36(uw(0)); mB(1) <= m25(dx02);
          mA(2) <= m36(vw(1)) - m36(vw(0)); mB(2) <= m25(dy02);
          mA(3) <= m36(vw(2)) - m36(vw(0)); mB(3) <= m25(dy01);

        when 10 =>
          mA(1) <= m36(vw(2)) - m36(vw(0)); mB(1) <= m25(dx01);
          mA(2) <= m36(vw(1)) - m36(vw(0)); mB(2) <= m25(dx02);

        when 11 =>
          cp(4) <= mP(1); cp(5) <= mP(2); cp(6) <= mP(3);

        when 12 =>
          cp(7) <= mP(1); cp(8) <= mP(2); cp(9) <= mP(3);

        when 13 =>
          cp(10) <= mP(1); cp(11) <= mP(2);

        when 14 =>
          for k2 in 0 to 5 loop
            graw(k2) <= resize(cp(2 * k2), 49) - resize(cp(2 * k2 + 1), 49);
          end loop;
          r_pc.lo_iw <= min3(iw(0), iw(1), iw(2));
          r_pc.hi_iw <= max3(iw(0), iw(1), iw(2));
          r_pc.lo_uw <= min3(uw(0), uw(1), uw(2));
          r_pc.hi_uw <= max3(uw(0), uw(1), uw(2));
          r_pc.lo_vw <= min3(vw(0), vw(1), vw(2));
          r_pc.hi_vw <= max3(vw(0), vw(1), vw(2));
          r_pc.s <= to_unsigned(s_sh, 5);
          r_pc.lod <= to_unsigned(lodv, 3);
          r_pc.tex <= r_tex;
          r_pc.shade <= r_shade;
          r_pc.cut <= r_flags(1);
          r_pc.emit <= r_flags(3);

        when 15 =>
          for i in 0 to 5 loop
            gabs(i) <= resize(unsigned(abs(graw(i))), 48);
          end loop;
          sh_g <= aabs_e + G_AREA_REC_NUM_LOG2 - 19 - G_GRAD_FRAC;

        when 29 =>
          -- the edge quotients: floor division's sign correction
          for i in 0 to 5 loop
            q := resize(signed('0' & dq(i)), eq_t'length);
            rr := resize(dr(i), er_t'length);
            if dneg(i) = '1' then
              if dr(i) = 0 then
                q := -q;
              else
                q := -q - 1;
                rr := resize(dd(i), er_t'length) - rr;
              end if;
            end if;
            eq(i) <= q;
            er(i) <= rr;
          end loop;
          ra <= ra_q;
          -- |g| ra in two 24-bit halves
          for i in 0 to 2 loop
            mA(i + 1) <= signed(resize(ra_q, 36)); mB(i + 1) <= signed('0' & gabs(i)(23 downto 0));
          end loop;
          gA(1) <= signed(resize(ra_q, 36)); gB(1) <= signed(resize(gabs(3)(23 downto 0), 36));
          gA(2) <= signed(resize(ra_q, 36)); gB(2) <= signed(resize(gabs(4)(23 downto 0), 36));

        when 30 =>
          mA(1) <= signed(resize(ra, 36)); mB(1) <= signed('0' & gabs(5)(23 downto 0));
          mA(2) <= signed(resize(ra, 36)); mB(2) <= signed('0' & gabs(0)(47 downto 24));
          mA(3) <= signed(resize(ra, 36)); mB(3) <= signed('0' & gabs(1)(47 downto 24));
          gA(1) <= signed(resize(ra, 36)); gB(1) <= signed(resize(gabs(2)(47 downto 24), 36));
          gA(2) <= signed(resize(ra, 36)); gB(2) <= signed(resize(gabs(3)(47 downto 24), 36));

        when 31 =>
          gA(1) <= signed(resize(ra, 36)); gB(1) <= signed(resize(gabs(4)(47 downto 24), 36));
          gA(2) <= signed(resize(ra, 36)); gB(2) <= signed(resize(gabs(5)(47 downto 24), 36));

        when 32 =>
          for i in 0 to 2 loop plo(i) <= resize(unsigned(mP(i + 1)), 71); end loop;

        when 33 =>
          plo(3) <= resize(unsigned(gP(1)), 71); plo(4) <= resize(unsigned(gP(2)), 71);
          plo(5) <= resize(unsigned(mP(1)), 71);
          phi(0) <= resize(unsigned(mP(2)), 71); phi(1) <= resize(unsigned(mP(3)), 71);

        when 34 =>
          phi(2) <= resize(unsigned(gP(1)), 71); phi(3) <= resize(unsigned(gP(2)), 71);

        when 35 =>
          phi(4) <= resize(unsigned(gP(1)), 71); phi(5) <= resize(unsigned(gP(2)), 71);

        when 36 =>
          for i in 0 to 5 loop
            gsum(i) <= shift_left(phi(i), 24) + plo(i);
          end loop;

        when 37 =>
          -- >> sh; the sign of g times the sign of area2; saturate to GRAD_SAT
          for i in 0 to 5 loop
            mag := shift_right(gsum(i), sh_g);
            if mag > G_GRAD_SAT then mag := to_unsigned(G_GRAD_SAT, 71); end if;
            neg := (graw(i) < 0) /= (area2 < 0);
            if neg then
              gr(i) <= -signed(resize(mag, 32));
            else
              gr(i) <= signed(resize(mag, 32));
            end if;
          end loop;

        -- row starts: P1 gx (xe1 16 + 8 - x0), P2 gy (16 first + 8 - y0), P3 gx (xe2 16 +
        -- 8 - x0), P4 gy (16 mid + 8 - y0), P5 gx qs1, P6 gx qs2, P7 gx (8 - x0)
        when 38 =>
          for k2 in 0 to 2 loop
            mA(k2 + 1) <= m36(gr(2 * k2 + 1)); mB(k2 + 1) <= yoff(first, vy(0));
          end loop;
          gA(1) <= m36(gr(0)); gB(1) <= xoff(eq(2 * seg1), vx(0));
          gA(2) <= m36(gr(2)); gB(2) <= xoff(eq(2 * seg1), vx(0));

        when 39 =>
          for k2 in 0 to 2 loop
            mA(k2 + 1) <= m36(gr(2 * k2 + 1)); mB(k2 + 1) <= yoff(mid, vy(0));
          end loop;
          gA(1) <= m36(gr(4)); gB(1) <= xoff(eq(2 * seg1), vx(0));
          gA(2) <= m36(gr(0)); gB(2) <= xoff(eq(4), vx(0));

        when 40 =>
          for k2 in 0 to 2 loop
            mA(k2 + 1) <= m36(gr(2 * k2)); mB(k2 + 1) <= resize(eq(2 * seg1 + 1), 25);
          end loop;
          gA(1) <= m36(gr(2)); gB(1) <= xoff(eq(4), vx(0));
          gA(2) <= m36(gr(4)); gB(2) <= xoff(eq(4), vx(0));

        when 41 =>
          for k2 in 0 to 2 loop
            mA(k2 + 1) <= m36(gr(2 * k2)); mB(k2 + 1) <= resize(eq(5), 25);
          end loop;
          gA(1) <= m36(gr(0)); gB(1) <= x8(vx(0));
          gA(2) <= m36(gr(2)); gB(2) <= x8(vx(0));
          rp(1) <= resize(mP(1), 72); rp(8) <= resize(mP(2), 72); rp(15) <= resize(mP(3), 72);

        when 42 =>
          gA(1) <= m36(gr(4)); gB(1) <= x8(vx(0));
          rp(3) <= resize(mP(1), 72); rp(10) <= resize(mP(2), 72); rp(17) <= resize(mP(3), 72);
          rp(0) <= gP(1); rp(7) <= gP(2);

        when 43 =>
          rp(4) <= resize(mP(1), 72); rp(11) <= resize(mP(2), 72); rp(18) <= resize(mP(3), 72);
          rp(14) <= gP(1); rp(2) <= gP(2);

        when 44 =>
          rp(5) <= resize(mP(1), 72); rp(12) <= resize(mP(2), 72); rp(19) <= resize(mP(3), 72);
          rp(9) <= gP(1); rp(16) <= gP(2);

        when 45 =>
          rp(6) <= gP(1); rp(13) <= gP(2);

        when 46 =>
          rp(20) <= gP(1);

        when 47 =>
          r_rec.first <= to_unsigned(first, 8);
          r_rec.mid <= to_unsigned(mid, 8);
          r_rec.fin <= to_unsigned(fin, 8);
          if seg1 = 0 then r_rec.b_right <= '1'; else r_rec.b_right <= '0'; end if;
          r_rec.l <= edge(eq(0), er(0), eq(1), er(1), edy(0), evalid(0) = '1');
          r_rec.s1 <= edge(eq(2), er(2), eq(3), er(3), edy(1), evalid(1) = '1');
          r_rec.s2 <= edge(eq(4), er(4), eq(5), er(5), edy(2), evalid(2) = '1');
          for k2 in 0 to 2 loop
            if k2 = 0 then
              a0 := shift_left(resize(signed('0' & iw(0)), G_ACC_BITS), G_GRAD_FRAC);
            elsif k2 = 1 then
              a0 := shift_left(resize(uw(0), G_ACC_BITS), G_GRAD_FRAC);
            else
              a0 := shift_left(resize(vw(0), G_ACC_BITS), G_GRAD_FRAC);
            end if;
            gx := resize(gr(2 * k2), G_ACC_BITS);
            gy := resize(gr(2 * k2 + 1), G_ACC_BITS);
            e1 := a0 + resize(rp(7 * k2), G_ACC_BITS) + resize(rp(7 * k2 + 1), G_ACC_BITS);
            e2 := a0 + resize(rp(7 * k2 + 2), G_ACC_BITS) + resize(rp(7 * k2 + 3), G_ACC_BITS);
            st0 := shift_left(gy + resize(rp(7 * k2 + 4), G_ACC_BITS), G_SUB_BITS);
            st2 := shift_left(gy + resize(rp(7 * k2 + 5), G_ACC_BITS), G_SUB_BITS);
            r_rec.col0(k2) <= a0 + resize(rp(7 * k2 + 6), G_ACC_BITS) + resize(rp(7 * k2 + 1), G_ACC_BITS);
            r_rec.cstep(k2) <= shift_left(gy, G_SUB_BITS);
            r_rec.pstep(k2) <= shift_left(gx, G_SUB_BITS);
            if has1 then
              r_rec.e1.e(k2) <= e1; r_rec.e1.s0(k2) <= st0;
              r_rec.e1.s1(k2) <= st0 + shift_left(gx, G_SUB_BITS);
            else
              r_rec.e1.e(k2) <= (others => '0'); r_rec.e1.s0(k2) <= (others => '0');
              r_rec.e1.s1(k2) <= (others => '0');
            end if;
            if has2 then
              r_rec.e2.e(k2) <= e2; r_rec.e2.s0(k2) <= st2;
              r_rec.e2.s1(k2) <= st2 + shift_left(gx, G_SUB_BITS);
            else
              r_rec.e2.e(k2) <= (others => '0'); r_rec.e2.s0(k2) <= (others => '0');
              r_rec.e2.s1(k2) <= (others => '0');
            end if;
          end loop;

        when others =>
          null;
      end case;
    end if;
  end process;
end architecture;
