-- gpu_sky: the 3D build's sky layer behind the engine's key pixels (architecture
-- §7b, ruling R59; the twin's gpu/sky.py).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point:
-- none.
--
-- Equals sky.row(y, heading) pixel for pixel on the view's rows, and on the strip's
-- rows above VIEW_TOP hud2.sky_strip_row (the gradient continued with t < 0, each
-- channel clamped to 0 .. 63; Stage 5c, R117). Boundary: the look-ahead beam (la_col,
-- la_row) in, the 12-bit sky pixel out SKY_LAT cycles after la_col shows it.
--   frame setup (fs_start, heading): the pan, each cloud lobe's column-0 offset dx0
--     and its square on the sky multiplier (15 issues), and the hill heights of the
--     column-0 group (4 ROM reads): 21 cycles.
--   line setup (la_col = 800, for the next row): the gradient (3 products) and each
--     lobe's row term (dy^2 >> (2ay - 8), 15 products) on the same multiplier, the
--     cloud tint, the hills' row: 22 cycles; committed at la_col = 1055.
--   pixel: per lobe dx^2 by increments ((dx+1)^2 = dx^2 + 2dx + 1, 2^22 at the 12-bit
--     wrap), the lobes' densities summed and saturated, the blend toward the tint,
--     the two hill layers from a profile read two ways per group of 4 columns (far
--     issued 4 columns ahead, near 3), the ramps, the 4x4 Bayer dither: 4 stages.
-- Longest-path candidate: the 15-lobe density sum (15 compares and a 15-input add of
-- 5-bit terms) is registered (dens) before the blend product uses it.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_const_pkg.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_sky is
  generic (G_FLAT : boolean := false);
  port (
    clk      : in  std_logic;
    rst      : in  std_logic;
    fs_start : in  std_logic;               -- frame setup, with the front picture's heading
    heading  : in  yaw_t;
    la_col   : in  unsigned(10 downto 0);
    la_row   : in  unsigned(9 downto 0);
    sky      : out c12_t
  );
end entity;

architecture rtl of gpu_sky is
  constant NL : natural := 15;
  constant HZ : natural := G_SKY_HORIZON_ROW;          -- 240
  subtype s12 is signed(11 downto 0);
  subtype sq_t is unsigned(22 downto 0);
  type s12_arr is array (0 to NL - 1) of s12;
  type sq_arr is array (0 to NL - 1) of sq_t;
  type qy_arr is array (0 to NL - 1) of unsigned(7 downto 0);
  type c5_arr is array (0 to NL - 1) of unsigned(4 downto 0);
  type c6_arr is array (0 to 2) of unsigned(5 downto 0);
  subtype h6 is unsigned(5 downto 0);

  function x0(l : natural) return natural is begin return G_CLOUDS(l, 0); end function;
  function y0(l : natural) return natural is begin return G_CLOUDS(l, 1); end function;

  -- frame registers
  signal fs_t : natural range 0 to 31 := 0;
  signal fs_busy : std_logic := '0';
  signal hd : yaw_t := (others => '0');
  signal pan12 : unsigned(11 downto 0) := (others => '0');
  signal dx0 : s12_arr := (others => (others => '0'));
  signal sq0 : sq_arr := (others => (others => '0'));
  signal hi_f0, hi_f1, hi_n0, hi_n1 : h6 := (others => '0');
  -- line setup (next) and line registers (current)
  signal ls_t : natural range 0 to 31 := 0;
  signal ls_busy, ls_done : std_logic := '0';
  signal ny : unsigned(9 downto 0) := (others => '0');
  signal n_g, c_g : c6_arr := (others => (others => '0'));
  signal n_qy, c_qy : qy_arr := (others => (others => '0'));
  signal n_in, c_in : std_logic_vector(0 to NL - 1) := (others => '0');
  signal n_k, c_k : natural range 0 to 15 := 0;               -- tint index
  signal n_up, c_up : signed(10 downto 0) := (others => '0'); -- rows above the horizon row
  signal n_below, c_below : std_logic := '0';
  signal n_by, c_by : natural range 0 to 3 := 0;
  -- the shared multiplier
  signal m_a : signed(15 downto 0) := (others => '0');
  signal m_b : signed(11 downto 0) := (others => '0');
  signal m_p : signed(27 downto 0);
  -- hill ROM
  signal h_re : std_logic;
  signal h_ra : unsigned(10 downto 0);
  signal h_rd : std_logic_vector(5 downto 0);
  signal tag : std_logic_vector(1 to 3) := (others => '0');    -- a far read in flight
  signal nxt_f : h6 := (others => '0');
  signal fetch_far : std_logic;
  -- pixel state and stages
  signal dx : s12_arr := (others => (others => '0'));
  signal sq : sq_arr := (others => (others => '0'));
  signal h0f, h1f, h0n, h1n : h6 := (others => '0');
  signal s1_c : c5_arr := (others => (others => '0'));
  signal s1_f : unsigned(1 downto 0) := (others => '0');
  signal s1_x, s2_x, s3_x : unsigned(1 downto 0) := (others => '0');
  signal s1_h0f, s1_h1f, s1_h0n, s1_h1n : h6 := (others => '0');
  signal s2_dens : unsigned(3 downto 0) := (others => '0');
  signal s2_hf, s2_hn : signed(7 downto 0) := (others => '0');
  signal s3_c : c6_arr := (others => (others => '0'));
  -- the tint (8 x 5 bits) and the hill lerp (8 x 2) are LUT multiplies, kept out of
  -- the DSP48E1s (ruling R71; resources.DSP_BY_FILE counts only u_m here)
  attribute use_dsp : string;
  attribute use_dsp of s3_c : signal is "no";
  attribute use_dsp of s2_hf : signal is "no";
  attribute use_dsp of s2_hn : signal is "no";
  signal s3_onf, s3_onn : std_logic := '0';
  signal s3_kf, s3_kn : natural range 0 to 15 := 0;
  signal s4 : c12_t := (others => '0');

  function gs(fc : integer; p : unsigned(11 downto 0)) return boolean is
    variable s : unsigned(11 downto 0);
  begin
    if fc < 1 or fc >= H_ACTIVE then
      return false;
    end if;
    s := to_unsigned(fc, 12) + p;
    return s(1 downto 0) = "00";
  end function;

  -- the next group's address of the column fc's group in profile `base`
  function next_addr(fc : integer; p : unsigned(11 downto 0); base : natural) return unsigned is
    variable s : unsigned(11 downto 0);
    variable g : unsigned(9 downto 0);
  begin
    s := to_unsigned(fc, 12) + p;
    g := s(11 downto 2) + 1;
    return to_unsigned(base, 11) + resize(g, 11);
  end function;

  function ahead(c : unsigned(10 downto 0); k : natural) return integer is
  begin
    if to_integer(c) + k >= H_TOTAL then
      return to_integer(c) + k - H_TOTAL;
    end if;
    return to_integer(c) + k;
  end function;
begin
  assert G_HILL_N = 1024 and G_PANORAMA = 4096 and G_HILL_STEP_LOG2 = 2
    report "gpu_sky: the profile layout" severity failure;

  u_m : entity work.gpu_mul generic map (AW => 16, BW => 12, LAT => 2)
    port map (clk => clk, en => '1', a => m_a, b => m_b, p => m_p);

  u_hill : entity work.gpu_mem_hill generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => h_re, ra0 => h_ra, rd0 => h_rd);

  -- hill reads: the frame setup's four, else the stream (far 4 columns ahead, near 3)
  fetch : process (fs_busy, fs_t, pan12, la_col)
    variable g0 : unsigned(9 downto 0);
    variable ff, fn : integer;
  begin
    g0 := pan12(11 downto 2);
    ff := ahead(la_col, 4);
    fn := ahead(la_col, 3);
    fetch_far <= '0';
    h_re <= '0';
    h_ra <= (others => '0');
    if fs_busy = '1' then
      h_re <= '1';
      case fs_t is
        when 2 => h_ra <= resize(g0, 11);
        when 3 => h_ra <= resize(g0 + 1, 11);
        when 4 => h_ra <= to_unsigned(G_HILL_N, 11) + resize(g0, 11);
        when 5 => h_ra <= to_unsigned(G_HILL_N, 11) + resize(g0 + 1, 11);
        when others => h_re <= '0';
      end case;
    elsif gs(ff, pan12) then
      h_re <= '1';
      h_ra <= next_addr(ff, pan12, 0);
      fetch_far <= '1';
    elsif gs(fn, pan12) then
      h_re <= '1';
      h_ra <= next_addr(fn, pan12, G_HILL_N);
    end if;
  end process;

  setup : process (clk)
    variable hs, pan : signed(12 downto 0);
    variable d : s12;
    variable lt : natural;
    variable v : signed(27 downto 0);
    variable q : unsigned(27 downto 0);
    variable kk : integer;
  begin
    if rising_edge(clk) then
      ls_done <= '0';
      -- ---------------------------------------------------------- frame setup
      if fs_start = '1' then
        assert ls_busy = '0' report "gpu_sky: frame setup during line setup" severity failure;
        hd <= heading;
        fs_busy <= '1';
        fs_t <= 1;
      elsif fs_busy = '1' then
        fs_t <= fs_t + 1;
        if fs_t = 1 then
          hs := resize(signed(hd), 13);
          pan := hs + shift_right(hs, 1) + shift_right(hs, 4) + shift_right(hs, 7);
          pan12 <= unsigned(pan(11 downto 0));
        end if;
        if fs_t >= 2 and fs_t < 2 + NL then
          d := signed(pan12 - to_unsigned(x0(fs_t - 2), 12));
          dx0(fs_t - 2) <= d;
          m_a <= resize(d, 16);
          m_b <= d;
        end if;
        if fs_t >= 5 and fs_t < 5 + NL then
          sq0(fs_t - 5) <= unsigned(m_p(22 downto 0));
        end if;
        case fs_t is
          when 5 => hi_f0 <= unsigned(h_rd);
          when 6 => hi_f1 <= unsigned(h_rd);
          when 7 => hi_n0 <= unsigned(h_rd);
          when 8 => hi_n1 <= unsigned(h_rd);
          when others => null;
        end case;
        if fs_t = 20 then
          fs_busy <= '0';
          fs_t <= 0;
        end if;
      end if;
      -- ---------------------------------------------------------- line setup
      if la_col = H_ACTIVE then
        assert fs_busy = '0' report "gpu_sky: line setup during frame setup" severity failure;
        ls_busy <= '1';
        ls_t <= 1;
        if la_row = V_TOTAL - 1 then
          ny <= (others => '0');
        else
          ny <= la_row + 1;
        end if;
      elsif ls_busy = '1' then
        ls_t <= ls_t + 1;
        if ls_t >= 1 and ls_t <= 3 then                   -- the gradient: KC * t
          m_a <= to_signed(G_SKY_GRAD_KC(ls_t - 1), 16);
          if ny < G_VIEW_TOP then
            m_b <= signed(resize(ny, 12)) - G_VIEW_TOP;              -- the strip: t < 0 (R117)
          else
            m_b <= signed(resize(resize(ny - G_VIEW_TOP, 8), 12));    -- t, 8 bits unsigned
          end if;
        end if;
        if ls_t >= 4 and ls_t < 4 + NL then                -- the lobes' dy^2
          d := signed(resize(ny, 12)) - to_signed(y0(ls_t - 4), 12);
          m_a <= resize(d, 16);
          m_b <= d;
        end if;
        if ls_t >= 4 and ls_t <= 6 then
          v := shift_right(m_p, G_SKY_GRAD_SHIFT) + G_SKY_TOP6(ls_t - 4);
          -- each channel clamped to 0 .. 63 (only the strip's rows reach past it)
          if v < 0 then
            n_g(ls_t - 4) <= (others => '0');
          elsif v > 63 then
            n_g(ls_t - 4) <= (others => '1');
          else
            n_g(ls_t - 4) <= unsigned(v(5 downto 0));
          end if;
        end if;
        if ls_t >= 7 and ls_t < 7 + NL then
          lt := ls_t - 7;
          q := shift_right(unsigned(m_p), G_SKY_QY_SH(lt));
          n_qy(lt) <= q(7 downto 0);
          n_in(lt) <= '1' when q < 256 else '0';
        end if;
        if ls_t = 1 then
          kk := to_integer(shift_right(signed(resize(ny, 12)) - G_SKY_CLOUD_MID, 2));
          if kk < 0 then n_k <= 0; elsif kk > 15 then n_k <= 15; else n_k <= kk; end if;
          n_up <= to_signed(HZ - 1, 11) - signed(resize(ny, 11));
          n_below <= '1' when ny >= HZ else '0';
          n_by <= to_integer(ny(1 downto 0));
        end if;
        if ls_t = 21 then
          ls_busy <= '0';
          ls_done <= '1';
          ls_t <= 0;
        end if;
      end if;
      if rst = '1' then
        fs_busy <= '0';
        fs_t <= 0;
        ls_busy <= '0';
        ls_t <= 0;
      end if;
    end if;
  end process;

  pixel : process (clk)
    variable q : unsigned(23 downto 0);
    variable sum : unsigned(7 downto 0);
    variable sx : unsigned(11 downto 0);
    variable df, dn : signed(7 downto 0);
    variable t : signed(7 downto 0);
    variable c : signed(7 downto 0);
    variable kf, kn : signed(8 downto 0);
    variable cc : c6_arr;
    variable o : unsigned(6 downto 0);
    variable r : c12_t;
    variable th : natural range 0 to 3;
    variable bt : unsigned(3 downto 0);

    function mulf(dd : signed(7 downto 0); f : unsigned(1 downto 0)) return signed is
      variable p : signed(9 downto 0);
    begin
      p := (others => '0');
      if f(0) = '1' then p := p + resize(dd, 10); end if;
      if f(1) = '1' then p := p + shift_left(resize(dd, 10), 1); end if;
      return shift_right(p, 2);
    end function;
  begin
    if rising_edge(clk) then
      -- far reads in flight: the data of the one issued 3 cycles ago is h_rd now
      tag <= fetch_far & tag(1 to 2);
      if tag(3) = '1' then
        nxt_f <= unsigned(h_rd);
      end if;
      -- ---------------------------------------------------------- commit
      if la_col = H_TOTAL - 1 then
        assert ls_busy = '0' report "gpu_sky: line setup not finished at the commit" severity failure;
        c_g <= n_g; c_qy <= n_qy; c_in <= n_in; c_k <= n_k; c_up <= n_up;
        c_below <= n_below; c_by <= n_by;
        dx <= dx0;
        sq <= sq0;
      end if;
      -- ---------------------------------------------------------- S0
      if la_col < H_ACTIVE then
        for l in 0 to NL - 1 loop
          q := resize(shift_right(sq(l), G_SKY_QX_SH(l)), 24) + c_qy(l);
          if c_in(l) = '1' and q < 256 then
            s1_c(l) <= resize(shift_right(256 - q(8 downto 0), 4), 5);
          else
            s1_c(l) <= (others => '0');
          end if;
          if dx(l) = 2047 then
            sq(l) <= to_unsigned(2 ** 22, 23);
          else
            sq(l) <= unsigned(resize(signed('0' & sq(l)) + shift_left(resize(dx(l), 24), 1) + 1, 23));
          end if;
          dx(l) <= dx(l) + 1;
        end loop;
        sx := resize(la_col, 12) + pan12;
        s1_f <= sx(1 downto 0);
        s1_x <= la_col(1 downto 0);
        if la_col = 0 then
          h0f <= hi_f0; h1f <= hi_f1; h0n <= hi_n0; h1n <= hi_n1;
          s1_h0f <= hi_f0; s1_h1f <= hi_f1; s1_h0n <= hi_n0; s1_h1n <= hi_n1;
        elsif sx(1 downto 0) = "00" then
          h0f <= h1f; h1f <= nxt_f; h0n <= h1n; h1n <= unsigned(h_rd);
          s1_h0f <= h1f; s1_h1f <= nxt_f; s1_h0n <= h1n; s1_h1n <= unsigned(h_rd);
        else
          s1_h0f <= h0f; s1_h1f <= h1f; s1_h0n <= h0n; s1_h1n <= h1n;
        end if;
      end if;
      -- ---------------------------------------------------------- S1
      sum := (others => '0');
      for l in 0 to NL - 1 loop
        sum := sum + s1_c(l);
      end loop;
      if sum > 15 then s2_dens <= to_unsigned(15, 4); else s2_dens <= sum(3 downto 0); end if;
      df := signed(resize(s1_h1f, 8)) - signed(resize(s1_h0f, 8));
      dn := signed(resize(s1_h1n, 8)) - signed(resize(s1_h0n, 8));
      s2_hf <= signed(resize(s1_h0f, 8)) + resize(mulf(df, s1_f), 8);
      s2_hn <= signed(resize(s1_h0n, 8)) + resize(mulf(dn, s1_f), 8);
      s2_x <= s1_x;
      -- ---------------------------------------------------------- S2
      for ch in 0 to 2 loop
        t := to_signed(G_SKY_TINT(c_k, ch), 8) - signed(resize(c_g(ch), 8));
        c := signed(resize(c_g(ch), 8)) + resize(shift_right(t * signed('0' & s2_dens), 4), 8);
        s3_c(ch) <= unsigned(c(5 downto 0));
      end loop;
      s3_onf <= '1' when resize(c_up, 9) < resize(s2_hf, 9) else '0';
      s3_onn <= '1' when resize(c_up, 9) < resize(s2_hn, 9) else '0';
      kf := shift_right(resize(s2_hf, 9) - resize(c_up, 9) - 1, 1);
      kn := shift_right(resize(s2_hn, 9) - resize(c_up, 9) - 1, 1);
      if kf > 15 then s3_kf <= 15; elsif kf < 0 then s3_kf <= 0; else s3_kf <= to_integer(kf); end if;
      if kn > 15 then s3_kn <= 15; elsif kn < 0 then s3_kn <= 0; else s3_kn <= to_integer(kn); end if;
      s3_x <= s2_x;
      -- ---------------------------------------------------------- S3
      cc := s3_c;
      if s3_onf = '1' then
        for ch in 0 to 2 loop cc(ch) := to_unsigned(G_SKY_RAMP_FAR(s3_kf, ch), 6); end loop;
      end if;
      if s3_onn = '1' then
        for ch in 0 to 2 loop cc(ch) := to_unsigned(G_SKY_RAMP_NEAR(s3_kn, ch), 6); end loop;
      end if;
      bt := to_unsigned(G_BAYER4(c_by, to_integer(s3_x)), 4);
      th := to_integer(bt(3 downto 2));
      for ch in 0 to 2 loop
        o := resize(cc(ch), 7) + th;
        o := shift_right(o, 2);
        if o > 15 then o := to_unsigned(15, 7); end if;
        r(11 - 4 * ch downto 8 - 4 * ch) := o(3 downto 0);
      end loop;
      if c_below = '1' then
        s4 <= to_unsigned(G_FOG_RGB12, 12);
      else
        s4 <= r;
      end if;
    end if;
  end process;

  sky <= s4;
end architecture;
