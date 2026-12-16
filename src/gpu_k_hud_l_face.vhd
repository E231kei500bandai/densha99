-- gpu_hud_face: the Stage 5c HUD's pixel stage, the picture's last stage (design
-- sections 22.2 and 22.7; the twin's hudhw.face_row: hud2.compose's base, overlay
-- and flash).
--
-- Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: none.
--
-- Equals hudhw.face_row (the stamp's choices made in gpu_hud_stamp).
--
-- Boundary: the look-ahead beam (la_col, la_row) as gpu_hud_lines has it; the two
-- line buffers' pixel (s_*, t_*) LINES_LAT = 3 cycles after la_col; base_in (the
-- picture under the face: the scene, the doors, the sky on the strip) BASE_LAT = 5
-- cycles after la_col; rgb out FACE_LAT = 23 cycles after la_col.
--   frame setup (setup, with the frame's view and stepped HUD state): the mode's
--     flags, the limit (bcd3), the needle's and the limit's directions (the sine
--     ROM read four times), and each linear form's value at the first dial row's
--     column 0 (eight products by a shared shift-add, 11 cycles each): about 100
--     cycles, inside vertical blanking.
--   per pixel: the forms by increments (a column adds 2a, a row 2b; X^2 by
--     4X + 4), the coverage of seven discs by compares, the tick octant ROM, the
--     alphas (shift-adds), then the twin's layer order, one per stage: base, the
--     shape buffer, the dial (chrome, lip, glass, sheen, track, zone, ticks, the
--     limit marker's edge and fill), the alarm bar, the text under the needle, the
--     stamp (gpu_hud_stamp's two windows), the needle's shadow, the needle,
--     the hub, its cap, the text over the needle, the flash; black outside the
--     active picture (the alarm bar, the flash and the calibration border would
--     reach into blanking).
-- No multiplier: every product is a shift-add (lerp8's 4-bit alphas, the constants
-- 45, 36, 48, 5) or the frame setup's sequential one.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.gpu_hud_pkg.all;
use work.gpu_hud_const_pkg.all;

entity gpu_hud_face is
  generic (G_FLAT : boolean := false);
  port (
    clk     : in  std_logic;
    rst     : in  std_logic;
    setup   : in  std_logic;                     -- one cycle in vertical blanking, vw and st valid
    vw      : in  view_t;
    st      : in  hud_state_t;
    la_col  : in  unsigned(10 downto 0);
    la_row  : in  unsigned(9 downto 0);
    s_on    : in  std_logic;
    s_col   : in  unsigned(11 downto 0);
    t_code  : in  unsigned(1 downto 0);
    t_col   : in  unsigned(11 downto 0);
    t_over  : in  std_logic;
    base_in : in  unsigned(11 downto 0);
    -- the stamp's two windows at the stamp stage, la + BASE_LAT + 12 (gpu_hud_stamp)
    z_ink   : in  std_logic_vector(0 to 1) := "00";
    z_blk   : in  std_logic_vector(0 to 1) := "00";
    z_fill0 : in  unsigned(11 downto 0) := (others => '0');
    z_fill1 : in  unsigned(11 downto 0) := (others => '0');
    z_swap  : in  std_logic := '0';
    rgb     : out unsigned(11 downto 0);
    busy    : out std_logic                      -- the frame setup is running
  );
end entity;

architecture rtl of gpu_hud_face is
  subtype c12 is unsigned(11 downto 0);
  subtype a4 is unsigned(3 downto 0);            -- an alpha in eighths, 0 .. 8
  subtype acc_t is signed(31 downto 0);
  subtype trig_t is signed(16 downto 0);

  -- ---- the rows (elaboration only)
  function bezel_row(first : boolean) return integer is
    variable yy, r : integer;
    variable res : integer := -1;
  begin
    for y in G2_GY - G2_R_BEZEL - 1 to G2_GY + G2_R_BEZEL loop
      yy := 2 * (y - G2_GY) + 1;
      if yy * yy + 1 <= G2R_BEZEL(0) then
        if first and res < 0 then res := y; end if;
        if not first then res := y; end if;
      end if;
    end loop;
    return res;
  end function;
  constant GROW0 : integer := bezel_row(true);   -- the dial's rows: the bezel covers a pixel
  constant GROW1 : integer := bezel_row(false);
  constant NROW0 : integer := G2_GY - G2_R_NEEDLE - 8;
  constant NROW1 : integer := G2_GY + G2_R_NEEDLE + 8;
  constant X0 : integer := 1 - 2 * G2_GX;        -- X at column 0
  constant Y0 : integer := 2 * (GROW0 - G2_GY) + 1;
  constant XS0 : integer := X0 - 2 * G2_SHEEN_DX;
  constant YS0 : integer := Y0 - 2 * G2_SHEEN_DY;
  constant EEND0 : integer := G2_END_C * Y0 + G2_END_S * X0;
  constant QUARTER : integer := G2_ANG_QUARTER;

  -- ---- shift-add helpers
  function cl8(v : signed) return a4 is
  begin
    if v < 0 then return to_unsigned(0, 4); end if;
    if v > 8 then return to_unsigned(8, 4); end if;
    return resize(unsigned(v), 4);
  end function;

  function ms4(x : unsigned(3 downto 0); k : unsigned(3 downto 0)) return unsigned is
    variable r : unsigned(7 downto 0) := (others => '0');
  begin
    for i in 0 to 3 loop
      if k(i) = '1' then r := r + shift_left(resize(x, 8), i); end if;
    end loop;
    return r;
  end function;

  -- hud2.lerp8 per 4-bit channel: (b (8 - a) + f a + 4) >> 3
  function lerp8(b, f : c12; a : a4) return c12 is
    variable r : c12;
    variable s : unsigned(7 downto 0);
    variable na : unsigned(3 downto 0);
  begin
    na := to_unsigned(8, 4) - a;
    for ch in 0 to 2 loop
      s := ms4(b(4 * ch + 3 downto 4 * ch), na) + ms4(f(4 * ch + 3 downto 4 * ch), a) + 4;
      r(4 * ch + 3 downto 4 * ch) := s(6 downto 3);
    end loop;
    return r;
  end function;

  function cov(r2 : unsigned(23 downto 0); t : hint_array) return a4 is
    variable n : unsigned(3 downto 0) := (others => '0');
  begin
    for k in 0 to 3 loop
      if r2 <= t(k) then n := n + 1; end if;
    end loop;
    return shift_left(n, 1);
  end function;

  function c(v : integer) return c12 is
  begin
    return to_unsigned(v, 12);
  end function;

  -- three BCD digits (at most 120, R140) to binary: x 100 = x 64 + x 32 + x 4, x 10 = x 8 + x 2
  function bcd3l(v : unsigned(11 downto 0)) return unsigned is
    variable h, t : unsigned(6 downto 0);
  begin
    h := resize(v(11 downto 8), 7);
    t := resize(v(7 downto 4), 7);
    return resize(shift_left(h, 6) + shift_left(h, 5) + shift_left(h, 2)
                  + shift_left(t, 3) + shift_left(t, 1) + resize(v(3 downto 0), 7), 7);
  end function;

  -- ---- frame registers
  signal calib, gauge_on, lim_on, wide, band_on, band_red, gold, flash : std_logic := '0';
  signal nc, ns, lc, ls : trig_t := (others => '0');
  signal offf, offe : acc_t := (others => '0');                 -- the needle's shadow: f, e offsets
  signal i_elim, i_flim, i_f0, i_e0 : acc_t := (others => '0'); -- at (X0, Y0)
  -- frame setup sequencer
  type fs_t is (F_IDLE, F_ANG, F_ROM, F_TRIG, F_MUL, F_SUM);
  signal fs : fs_t := F_IDLE;
  signal fk : natural range 0 to 15 := 0;
  signal fb : natural range 0 to 15 := 0;
  signal ang_n, ang_l : unsigned(11 downto 0) := (others => '0');
  signal q_n, q_l : unsigned(1 downto 0) := (others => '0');
  signal sin_ra : unsigned(9 downto 0) := (others => '0');
  signal sin_rd : std_logic_vector(14 downto 0);
  type sv_t is array (0 to 3) of signed(16 downto 0);
  signal sv : sv_t := (others => (others => '0'));               -- SINE[r_n], SINE[Q - r_n], same for the limit
  type pr_t is array (0 to 7) of acc_t;
  signal pr : pr_t := (others => (others => '0'));
  signal macc : acc_t := (others => '0');

  -- ---- P0: the beam and the forms at it
  signal px_x : unsigned(10 downto 0) := (others => '0');
  signal px_y : unsigned(9 downto 0) := (others => '0');
  signal xx, yy : signed(12 downto 0) := (others => '0');       -- X, Y (half px, odd)
  signal x2, xs2, y2, ys2 : unsigned(23 downto 0) := (others => '0');
  signal e_lim, f_lim, e_end, f0, e0 : acc_t := (others => '0');
  signal r_elim, r_flim, r_eend, r_f0, r_e0 : acc_t := (others => '0');  -- the next row's column 0
  signal p0_grow, p0_nrow, p0_cedge, p0_shelf, p0_act : std_logic := '0';
  signal p0_band : unsigned(1 downto 0) := "00";                 -- 0 none, 1 edge, 2 red, 3 glass

  -- ---- F1 .. F4
  type f_t is record
    grow, nrow, cedge, shelf, act, dial, mon, nok0, nok1, past, stop, eside, tok : std_logic;
    band : unsigned(1 downto 0);
    abez, aface, alip, ashd, azin, ahub, acap, aend, az : a4;
    ci : unsigned(3 downto 0);
    hi : unsigned(3 downto 0);
    mh, ae, hn0, hn1, ae0, ae1, e0 : acc_t;
    a1, a2, a3, a4s, atrk, ared, ame, amf, nsh, na : a4;
    chrome, tickc, ncol, hcol : c12;
  end record;
  constant F_ZERO : f_t := (grow | nrow | cedge | shelf | act | dial | mon | nok0 | nok1 | past | stop | eside | tok => '0',
                            band => "00", ci | hi => (others => '0'),
                            abez | aface | alip | ashd | azin | ahub | acap | aend | az => (others => '0'),
                            a1 | a2 | a3 | a4s | atrk | ared | ame | amf | nsh | na => (others => '0'),
                            mh | ae | hn0 | hn1 | ae0 | ae1 | e0 => (others => '0'),
                            chrome | tickc | ncol | hcol => (others => '0'));
  signal f1, f2, f3, f4 : f_t := F_ZERO;
  signal tick_ra : unsigned(11 downto 0) := (others => '0');
  signal tick_rd : std_logic_vector(1 downto 0);
  signal ld1, ld2 : std_logic_vector(27 downto 0) := (others => '0');   -- the line buffers' pixel, delayed

  -- ---- the blend chain
  type px_t is record
    cedge, shelf, act : std_logic;
    band : unsigned(1 downto 0);
    a1, a2, a3, a4s, atrk, ared, atick, ame, amf, nsh, na, ahub, acap : a4;
    chrome, tickc, ncol, hcol, tint : c12;
    son, tunder, tover : std_logic;
    scol, tcol : c12;
  end record;
  constant NST : natural := 18;
  type pxa_t is array (0 to NST) of px_t;
  type ca_t is array (0 to NST) of c12;
  signal pp : pxa_t;
  signal oo : ca_t := (others => (others => '0'));
  signal p0x : px_t;
begin
  assert G2_ANG_PER_KMH = 24 and G2_FINE = 4 report "gpu_hud_face: the angle's shift-adds" severity failure;
  assert G2_MARK_K = 36 and G2_NEEDLE_TAPER = 32 report "gpu_hud_face: the constant shift-adds" severity failure;
  assert G2_GY + G2_R_BEZEL < V_ACTIVE report "gpu_hud_face: the dial's rows" severity failure;

  u_sine : entity work.gpu_mem_hud_sine generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => '1', ra0 => sin_ra, rd0 => sin_rd);
  u_tick : entity work.gpu_mem_hud_tick generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => '1', ra0 => tick_ra, rd0 => tick_rd);

  busy <= '0' when fs = F_IDLE else '1';

  -- ================================================================ frame setup
  frame : process (clk)
    variable lim : unsigned(6 downto 0);
    variable a : signed(13 downto 0);
    variable nd_a : unsigned(11 downto 0);
    variable lk : unsigned(11 downto 0);
    variable r : unsigned(11 downto 0);
    variable q : unsigned(1 downto 0);
    variable sn, cn : signed(16 downto 0);
    variable opa : trig_t;
    variable kk : natural;
    variable thr_ok, brk_ok : boolean;

    procedure quad(x : in unsigned(11 downto 0); rr : out unsigned(11 downto 0); qq : out unsigned(1 downto 0)) is
    begin
      if x >= 3 * QUARTER then rr := x - 3 * QUARTER; qq := "11";
      elsif x >= 2 * QUARTER then rr := x - 2 * QUARTER; qq := "10";
      elsif x >= QUARTER then rr := x - QUARTER; qq := "01";
      else rr := x; qq := "00";
      end if;
    end procedure;

    procedure trig(s0, c0 : in signed(16 downto 0); qq : in unsigned(1 downto 0);
                   so, co : out signed(16 downto 0)) is
    begin
      case qq is
        when "00" => so := s0; co := c0;
        when "01" => so := c0; co := -s0;
        when "10" => so := -s0; co := -c0;
        when others => so := -c0; co := s0;
      end case;
    end procedure;
  begin
    if rising_edge(clk) then
      case fs is
        when F_IDLE =>
          if setup = '1' then
            calib <= '1' when vw.mode = M_CALIB else '0';
            gauge_on <= '0' when vw.mode = M_CALIB else '1';
            lim := bcd3l(vw.limit_bcd);
            lim_on <= '1' when lim /= 0 and lim < HUD_FULL_KMH else '0';
            wide <= '1' when lim < 40 else '0';
            band_on <= '1' when st.ban = banner_t'pos(BN_EMERGENCY) or st.ban = banner_t'pos(BN_ATS) else '0';
            band_red <= vw.frame_ctr(HUD_BLINK_BIT);
            thr_ok := unsigned(vw.sw(15 downto 10)) = 0;
            brk_ok := vw.sw(9 downto 0) = "1111111110";        -- R138: SW0 rests down
            gold <= '1' when thr_ok and brk_ok and vw.frame_ctr(HUD_BLINK_BIT) = '1' else '0';
            flash <= vw.fx_flash and vw.frame_ctr(2);
            -- the needle: ANG_ZERO - nd >> FINE, a turn added below 0
            nd_a := resize(shift_right(st.nd, G2_FINE), 12);
            a := to_signed(G2_ANG_ZERO, 14) - signed(resize(nd_a, 14));
            if a < 0 then a := a + G2_ANG_TURN; end if;
            ang_n <= unsigned(a(11 downto 0));
            -- the limit: ANG_ZERO - lim x 24 (x 16 + x 8)
            lk := shift_left(resize(lim, 12), 4) + shift_left(resize(lim, 12), 3);
            a := to_signed(G2_ANG_ZERO, 14) - signed(resize(lk, 14));
            if a < 0 then a := a + G2_ANG_TURN; end if;
            ang_l <= unsigned(a(11 downto 0));
            fs <= F_ANG;
          end if;
        when F_ANG =>
          quad(ang_n, r, q);
          q_n <= q;
          ang_n <= r;
          quad(ang_l, r, q);
          q_l <= q;
          ang_l <= r;
          fk <= 0;
          fs <= F_ROM;
        when F_ROM =>
          -- four reads issued on consecutive cycles, each back MEM_LAT = 3 later
          case fk is
            when 0 => sin_ra <= ang_n(9 downto 0);
            when 1 => sin_ra <= to_unsigned(QUARTER, 10) - ang_n(9 downto 0);
            when 2 => sin_ra <= ang_l(9 downto 0);
            when 3 => sin_ra <= to_unsigned(QUARTER, 10) - ang_l(9 downto 0);
            when others => null;
          end case;
          if fk >= 4 and fk <= 7 then
            sv(fk - 4) <= signed(resize(unsigned(sin_rd), 17));
          end if;
          if fk = 7 then
            fs <= F_TRIG;
          end if;
          fk <= fk + 1;
        when F_TRIG =>
          trig(sv(0), sv(1), q_n, sn, cn);
          ns <= sn;
          nc <= cn;
          trig(sv(2), sv(3), q_l, sn, cn);
          ls <= sn;
          lc <= cn;
          fk <= 0;
          fb <= 0;
          macc <= (others => '0');
          fs <= F_MUL;
        when F_MUL =>
          -- pr(k) = operand x |K| (K = Y0 or X0, both negative), a bit a cycle
          case fk is
            when 0 | 2 => opa := lc;
            when 1 | 3 => opa := ls;
            when 4 | 6 => opa := nc;
            when others => opa := ns;
          end case;
          case fk is
            when 0 | 3 | 5 | 6 => kk := -Y0;
            when others => kk := -X0;
          end case;
          if to_unsigned(kk, 12)(fb) = '1' then
            macc <= macc + shift_left(resize(opa, 32), fb);
          end if;
          if fb = 11 then
            fb <= 0;
            if to_unsigned(kk, 12)(fb) = '1' then
              pr(fk) <= -(macc + shift_left(resize(opa, 32), fb));
            else
              pr(fk) <= -macc;
            end if;
            macc <= (others => '0');
            if fk = 7 then
              fs <= F_SUM;
            else
              fk <= fk + 1;
            end if;
          else
            fb <= fb + 1;
          end if;
        when F_SUM =>
          i_elim <= pr(0) + pr(1);                 -- lc Y0 + ls X0
          i_flim <= pr(2) - pr(3);                 -- lc X0 - ls Y0
          i_f0 <= pr(4) - pr(5);                   -- nc X0 - ns Y0
          i_e0 <= pr(6) + pr(7);                   -- nc Y0 + ns X0
          -- the shadow's offset (X - 2 NSH_X, Y - 2 NSH_Y): f - 4 nc + 6 ns, e - 6 nc - 4 ns
          offf <= -shift_left(resize(nc, 32), 2) + shift_left(resize(ns, 32), 2) + shift_left(resize(ns, 32), 1);
          offe <= -shift_left(resize(nc, 32), 2) - shift_left(resize(nc, 32), 1) - shift_left(resize(ns, 32), 2);
          fs <= F_IDLE;
      end case;
      if rst = '1' then
        fs <= F_IDLE;
      end if;
    end if;
  end process;

  -- ================================================================ P0
  beam : process (clk)
    variable yn : signed(12 downto 0);
    variable y : integer;
  begin
    if rising_edge(clk) then
      px_x <= la_col;
      px_y <= la_row;
      p0_act <= '1' when la_col < H_ACTIVE and la_row < V_ACTIVE else '0';
      y := to_integer(la_row);
      if la_col = 0 then
        xx <= to_signed(X0, 13);
        x2 <= to_unsigned(X0 * X0, 24);
        xs2 <= to_unsigned(XS0 * XS0, 24);
        e_end <= r_eend;
        e_lim <= r_elim;
        f_lim <= r_flim;
        f0 <= r_f0;
        e0 <= r_e0;
        yn := shift_left(signed(resize(la_row, 13)), 1) - (2 * G2_GY - 1);
        yy <= yn;
        if y = GROW0 then
          y2 <= to_unsigned(Y0 * Y0, 24);
          ys2 <= to_unsigned(YS0 * YS0, 24);
          e_end <= to_signed(EEND0, 32);
          e_lim <= i_elim;
          f_lim <= i_flim;
          f0 <= i_f0;
          e0 <= i_e0;
          r_eend <= to_signed(EEND0 + 2 * G2_END_C, 32);
          r_elim <= i_elim + shift_left(resize(lc, 32), 1);
          r_flim <= i_flim - shift_left(resize(ls, 32), 1);
          r_f0 <= i_f0 - shift_left(resize(ns, 32), 1);
          r_e0 <= i_e0 + shift_left(resize(nc, 32), 1);
        else
          -- (Y)^2 = (Y - 2)^2 + 4 Y - 4
          y2 <= unsigned(signed(y2) + shift_left(resize(yn, 24), 2) - 4);
          ys2 <= unsigned(signed(ys2) + shift_left(resize(yn - 2 * G2_SHEEN_DY, 24), 2) - 4);
          r_eend <= r_eend + 2 * G2_END_C;
          r_elim <= r_elim + shift_left(resize(lc, 32), 1);
          r_flim <= r_flim - shift_left(resize(ls, 32), 1);
          r_f0 <= r_f0 - shift_left(resize(ns, 32), 1);
          r_e0 <= r_e0 + shift_left(resize(nc, 32), 1);
        end if;
        -- the row's flags
        p0_grow <= '1' when gauge_on = '1' and y >= GROW0 and y <= GROW1 else '0';
        p0_nrow <= '1' when gauge_on = '1' and y >= NROW0 and y <= NROW1 else '0';
        p0_shelf <= '1' when y >= G2_SHELF_TOP else '0';
        if band_on = '1' and y >= G2_BAND_Y0 and y < G2_BAND_Y1 then
          if y < G2_BAND_Y0 + G2_BAND_EDGE_H or y >= G2_BAND_Y1 - G2_BAND_EDGE_H then
            p0_band <= "01";
          elsif band_red = '1' then
            p0_band <= "10";
          else
            p0_band <= "11";
          end if;
        else
          p0_band <= "00";
        end if;
        p0_cedge <= '1' when y < G2_CALIB_BORDER or y >= V_ACTIVE - G2_CALIB_BORDER else '0';
      else
        xx <= xx + 2;
        x2 <= unsigned(signed(x2) + shift_left(resize(xx, 24), 2) + 4);
        xs2 <= unsigned(signed(xs2) + shift_left(resize(xx - 2 * G2_SHEEN_DX, 24), 2) + 4);
        e_end <= e_end + 2 * G2_END_S;
        e_lim <= e_lim + shift_left(resize(ls, 32), 1);
        f_lim <= f_lim + shift_left(resize(lc, 32), 1);
        f0 <= f0 + shift_left(resize(nc, 32), 1);
        e0 <= e0 + shift_left(resize(ns, 32), 1);
      end if;
    end if;
  end process;

  -- ================================================================ F1 .. F4
  front : process (clk)
    variable r2, r2s : unsigned(23 downto 0);
    variable ax, ay : signed(12 downto 0);
    variable d : signed(12 downto 0);
    variable d45 : signed(19 downto 0);
    variable u, v, hi, lo : unsigned(11 downto 0);
    variable ui : signed(12 downto 0);
    variable t1 : signed(13 downto 0);
    variable z, f, e : acc_t;
    variable w : signed(37 downto 0);
    variable g : f_t;
    variable az, sel, a_zone, a_red : a4;
    variable m8 : unsigned(7 downto 0);
    variable hy : signed(12 downto 0);
  begin
    if rising_edge(clk) then
      -- F1: sums, compares, the tick address
      g := F_ZERO;
      g.grow := p0_grow;
      g.nrow := p0_nrow;
      g.shelf := p0_shelf;
      g.act := p0_act;
      g.band := p0_band;
      g.cedge := '1' when p0_cedge = '1' or px_x < G2_CALIB_BORDER or px_x >= H_ACTIVE - G2_CALIB_BORDER else '0';
      r2 := x2 + y2;
      r2s := xs2 + ys2;
      g.abez := cov(r2, G2R_BEZEL);
      g.aface := cov(r2, G2R_FACE);
      g.alip := cov(r2, G2R_LIP);
      g.ashd := cov(r2s, G2R_SHEEN);
      g.azin := cov(r2, G2R_ZONE);
      g.ahub := cov(r2, G2R_HUB);
      g.acap := cov(r2, G2R_CAP);
      t1 := shift_right(resize(xx, 14) + resize(yy, 14) + 288, 6);
      if t1 < 0 then g.ci := (others => '0');
      elsif t1 > 8 then g.ci := to_unsigned(8, 4);
      else g.ci := unsigned(t1(3 downto 0)); end if;
      ax := abs(xx);
      ay := abs(yy);
      d := yy - ax;
      g.dial := '1' when d < G2_GAP_D else '0';
      d45 := shift_left(resize(d, 20), 5) + shift_left(resize(d, 20), 3) + shift_left(resize(d, 20), 2) + resize(d, 20);
      g.aend := cl8(4 - shift_right(d45, 4));
      g.az := cl8(shift_right(e_lim, 12) + 4);
      g.eside := '1' when e_end < 0 else '0';
      g.past := '1' when e_lim > -(2 ** 15) else '0';
      g.stop := '1' when e_end < 3 * 2 ** 15 else '0';
      u := unsigned(resize(shift_right(ax, 1), 12));
      v := unsigned(resize(shift_right(ay, 1), 12));
      if u >= v then hi := u; lo := v; else hi := v; lo := u; end if;
      ui := signed(resize(hi, 13)) - G2_OCT_U0;
      g.tok := '1' when ui >= 0 and ui < G2_OCT_N and lo < G2_OCT_N and d < G2_GAP_D else '0';
      tick_ra <= unsigned(ui(5 downto 0)) & lo(5 downto 0);
      -- the limit marker: along its ray, and its half width there
      z := f_lim - G2_MARK_TIP * 2 ** 15;
      g.mh := shift_right(shift_left(z, 5) + shift_left(z, 2), 6);
      g.ae := abs(e_lim);
      g.mon := '1' when f_lim >= (G2_MARK_TIP - 1) * 2 ** 15 and f_lim <= (G2_MARK_BASE + 1) * 2 ** 15 else '0';
      -- the needle, its shadow (1) and itself (0): half width (HW0 << 12) - (f x 32) >> 10 (R148)
      f := f0 + offf;
      e := e0 + offe;
      g.nok1 := '1' when f >= -(G2_R_TAIL * 2 ** 15) and f <= G2_R_NEEDLE * 2 ** 15 else '0';
      w := shift_left(resize(f, 38), 5);
      g.hn1 := G2_NEEDLE_HW0 * 2 ** 12 - resize(shift_right(w, 10), 32);
      g.ae1 := abs(e);
      g.nok0 := '1' when f0 >= -(G2_R_TAIL * 2 ** 15) and f0 <= G2_R_NEEDLE * 2 ** 15 else '0';
      w := shift_left(resize(f0, 38), 5);
      g.hn0 := G2_NEEDLE_HW0 * 2 ** 12 - resize(shift_right(w, 10), 32);
      g.ae0 := abs(e0);
      g.e0 := e0;
      hy := shift_right(yy + 2 * G2_R_HUB, 2);
      if hy < 0 then g.hi := (others => '0');
      elsif hy > 9 then g.hi := to_unsigned(9, 4);
      else g.hi := unsigned(hy(3 downto 0)); end if;
      f1 <= g;

      -- F2: the dial's alphas and colours, the needle's
      g := f1;
      g.chrome := c(G2_CHROME(to_integer(f1.ci)));
      g.a1 := f1.abez - f1.aface;
      g.a2 := f1.alip - f1.aface;
      g.a3 := f1.aface;
      if f1.aface > f1.ashd then g.a4s := shift_right(f1.aface - f1.ashd, 2); else g.a4s := (others => '0'); end if;
      a_zone := (others => '0');
      if f1.aface > f1.azin then a_zone := f1.aface - f1.azin; end if;
      if a_zone > f1.aend then a_zone := f1.aend; end if;
      if wide = '1' then
        if f1.eside = '1' then sel := to_unsigned(8, 4); else sel := f1.az; end if;
      else
        if f1.eside = '1' then sel := f1.az; else sel := (others => '0'); end if;
      end if;
      m8 := ms4(a_zone, sel);
      a_red := m8(6 downto 3);
      g.ared := (others => '0');
      g.atrk := (others => '0');
      g.tickc := c(G2C_TICK);
      g.ame := (others => '0');
      g.amf := (others => '0');
      if lim_on = '1' then
        g.ared := a_red;
        g.atrk := shift_right(a_zone - a_red, 1);
        if (wide = '1' and (f1.past = '1' or f1.stop = '1')) or (wide = '0' and f1.past = '1' and f1.stop = '1') then
          g.tickc := c(G2C_TICK_HOT);
        end if;
        if f1.mon = '1' then
          g.ame := cl8(shift_right(f1.mh + (2 ** 15 + 2 ** 14) - f1.ae, 12) + 4);
          g.amf := cl8(shift_right(f1.mh - f1.ae, 12) + 4);
        end if;
      end if;
      g.nsh := (others => '0');
      g.na := (others => '0');
      if f1.nok1 = '1' then
        g.nsh := cl8(shift_right(f1.hn1 - f1.ae1, 12) + 4);
      end if;
      if f1.nok0 = '1' then
        g.na := cl8(shift_right(f1.hn0 - f1.ae0, 12) + 4);
      end if;
      g.ncol := c(G2_NEEDLE(to_integer(cl8(shift_right(f1.e0, 12) + 4))));
      g.hcol := c(G2_HUB(to_integer(f1.hi)));
      f2 <= g;

      -- F3: the shadow's 5/8, the gates
      g := f2;
      m8 := ms4(f2.nsh, to_unsigned(5, 4));
      g.nsh := m8(6 downto 3);
      if f2.grow = '0' then
        g.a1 := (others => '0'); g.a2 := (others => '0'); g.a3 := (others => '0'); g.a4s := (others => '0');
        g.atrk := (others => '0'); g.ared := (others => '0'); g.ame := (others => '0'); g.amf := (others => '0');
        g.tok := '0';
      end if;
      if f2.nrow = '0' then
        g.nsh := (others => '0'); g.na := (others => '0'); g.ahub := (others => '0'); g.acap := (others => '0');
      end if;
      f3 <= g;
      f4 <= f3;

      -- the line buffers' pixel (at LINES_LAT = 3), held to BASE_LAT = 5
      ld1 <= s_on & std_logic_vector(s_col) & std_logic_vector(t_code) & std_logic_vector(t_col) & t_over;
      ld2 <= ld1;
    end if;
  end process;

  -- ================================================================ the blend chain
  -- p0x: everything a pixel's stages use, at BASE_LAT
  process (f4, ld2, tick_rd)
    variable p : px_t;
  begin
    p.cedge := f4.cedge;
    p.shelf := f4.shelf;
    p.act := f4.act;
    p.band := f4.band;
    p.a1 := f4.a1; p.a2 := f4.a2; p.a3 := f4.a3; p.a4s := f4.a4s;
    p.atrk := f4.atrk; p.ared := f4.ared; p.ame := f4.ame; p.amf := f4.amf;
    p.nsh := f4.nsh; p.na := f4.na; p.ahub := f4.ahub; p.acap := f4.acap;
    if f4.tok = '1' then
      p.atick := to_unsigned(G2_DA8(to_integer(unsigned(tick_rd))), 4);
    else
      p.atick := (others => '0');
    end if;
    p.chrome := f4.chrome; p.tickc := f4.tickc; p.ncol := f4.ncol; p.hcol := f4.hcol;
    p.son := ld2(27);
    p.scol := unsigned(ld2(26 downto 15));
    p.tunder := '1' when ld2(14 downto 13) /= "00" and ld2(0) = '0' else '0';
    p.tover := '1' when ld2(14 downto 13) /= "00" and ld2(0) = '1' else '0';
    p.tcol := unsigned(ld2(12 downto 1));
    p.tint := (others => '0');
    p0x <= p;
  end process;

  blend : process (clk)
    variable o : c12;
    variable p : px_t;
  begin
    if rising_edge(clk) then
      for k in 0 to NST - 1 loop
        if k = 0 then p := p0x; else p := pp(k); end if;
        o := oo(k);
        case k is
          when 0 =>                                   -- the base, the shape buffer
            if calib = '1' then
              if p.cedge = '1' then
                if gold = '1' then o := c(16#FD0#); else o := c(16#0DF#); end if;
              else
                o := (others => '0');
              end if;
            elsif p.shelf = '1' then
              o := (others => '0');
            else
              o := base_in;
            end if;
            if p.son = '1' then o := p.scol; end if;
          when 1 =>                                   -- the glass tints what was under the dial
            p.tint := ((o srl 2) and c(16#333#)) + G2C_DIAL_TINT;
            o := lerp8(o, p.chrome, p.a1);
          when 2 => o := lerp8(o, c(G2C_LIP), p.a2);
          when 3 => o := lerp8(o, p.tint, p.a3);
          when 4 => o := lerp8(o, c(G2C_SHEEN), p.a4s);
          when 5 => o := lerp8(o, c(G2C_TRACK), p.atrk);
          when 6 => o := lerp8(o, c(G2C_ZONE), p.ared);
          when 7 => o := lerp8(o, p.tickc, p.atick);
          when 8 => o := lerp8(o, c(G2C_MARK_EDGE), p.ame);
          when 9 => o := lerp8(o, c(G2C_MARK), p.amf);
          when 10 =>                                  -- the alarm bar
            case p.band is
              when "01" => o := c(G2C_BAND_EDGE);
              when "10" => o := c(G2C_BAND_RED);
              when "11" => o := ((o srl 2) and c(16#333#)) + ((o srl 3) and c(16#111#)) + G2C_BAND_TINT;
              when others => null;
            end case;
          when 11 =>
            if p.tunder = '1' then o := p.tcol; end if;
          when 12 =>                                  -- the stamp: its runs in the frame's order
            if z_swap = '1' then
              if z_ink(1) = '1' then o := z_fill1; elsif z_blk(1) = '1' then o := (others => '0'); end if;
              if z_ink(0) = '1' then o := z_fill0; elsif z_blk(0) = '1' then o := (others => '0'); end if;
            else
              if z_ink(0) = '1' then o := z_fill0; elsif z_blk(0) = '1' then o := (others => '0'); end if;
              if z_ink(1) = '1' then o := z_fill1; elsif z_blk(1) = '1' then o := (others => '0'); end if;
            end if;
          when 13 => o := lerp8(o, c(G2C_NEEDLE_SHADE), p.nsh);
          when 14 => o := lerp8(o, p.ncol, p.na);
          when 15 => o := lerp8(o, p.hcol, p.ahub);
          when 16 => o := lerp8(o, c(G2C_CAP), p.acap);
          when others =>
            if p.tover = '1' then o := p.tcol; end if;
            if flash = '1' then o := o or c(FLASH_MASK); end if;
            if p.act = '0' then o := (others => '0'); end if;   -- blanking
        end case;
        oo(k + 1) <= o;
        pp(k + 1) <= p;
      end loop;
    end if;
  end process;
  rgb <= oo(NST);
end architecture;
