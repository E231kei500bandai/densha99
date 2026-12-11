-- gpu_scanout: the front colour buffer doubled into the 3D view's screen rows, the
-- sky behind its key, the 'h' smoothing and the stop sight (architecture §7b, ruling
-- R41, R59; the twin's gpu/scanout.py scene_rows and sight_masks; on the strip's rows
-- above the view, the sky alone: hud2.sky_strip_row, Stage 5c).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point:
-- none.
--
-- Equals scanout.scene_rows(colour, heading, LOOK_DEFAULT) with the sight marks over
-- it (when sight_on) at every screen row 80 .. 499. Boundary: the look-ahead beam in,
-- the buffer's scan-out port (sr_data 3 cycles after sr_addr), ext_scene out SCAN_LAT
-- cycles after la_col shows the pixel. Rows outside the view read nothing (ext_scene
-- there is not used). After reset, until the first swap (front_valid low), every
-- buffer word counts as the key: the view is the sky alone.
--   line setup (la_col = 800, for the next row): the buffer row's base by * 400 (by
--     shift-adds), the rounding bit, the sight's runs for the row (a LUT row of the
--     generated table, eye height default); committed at la_col = 1055.
--   pixel: one buffer read a column at word (x + 1) >> 1: an even column uses it, an
--     odd column takes the word before it and this one; a key word (and the right
--     edge) becomes the sky pixel at that screen column; the per-channel mean
--     (a + b + (y & 1)) >> 1; the sight's gold and edge runs over it: 5 stages, the
--     sky's 4 inside them.
-- Longest-path candidate: the buffer read data (fan-in from the front buffer's 30
-- blocks) is registered in gpu_fb's lane select; here it meets only the key compare
-- and the mean before the output register.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_const_pkg.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_scanout is
  generic (G_FLAT : boolean := false);
  port (
    clk         : in  std_logic;
    rst         : in  std_logic;
    fs_start    : in  std_logic;             -- the sky's frame setup
    heading     : in  yaw_t;                 -- the front picture's heading
    sight_on    : in  std_logic;             -- the current view's sight (M_APPROACH, M_SCORE)
    front_valid : in  std_logic;
    la_col      : in  unsigned(10 downto 0);
    la_row      : in  unsigned(9 downto 0);
    sr_en       : out std_logic;
    sr_addr     : out faddr_t;
    sr_data     : in  c12_t;
    ext_scene   : out c12_t
  );
end entity;

architecture rtl of gpu_scanout is
  constant NR : natural := G_SIGHT_NRUNS;
  type run_t is record
    lo, hi : natural range 0 to 1023;
    gold : std_logic;
  end record;
  type runs_t is array (0 to NR - 1) of run_t;
  constant RZ : runs_t := (others => (lo => 0, hi => 0, gold => '0'));

  signal sky : c12_t;
  -- line registers
  signal n_ok, c_ok : std_logic := '0';               -- a row of the view
  signal n_base, c_base : faddr_t := (others => '0');
  signal n_rnd, c_rnd : std_logic := '0';
  signal n_strip, c_strip : std_logic := '0';          -- a strip row above the view: the sky
  signal n_runs, c_runs : runs_t := RZ;
  -- pixel stages
  signal rd_en : std_logic := '0';
  signal rd_addr : faddr_t := (others => '0');
  type sflags_t is record
    odd, last, gold, edge, strip : std_logic;
  end record;
  constant SZ : sflags_t := (others => '0');
  type sp_t is array (1 to 4) of sflags_t;
  signal sp : sp_t := (others => SZ);
  signal rnd_d : std_logic_vector(1 to 4) := (others => '0');
  signal prev : c12_t := (others => '0');
  signal o : c12_t := (others => '0');
begin
  u_sky : entity work.gpu_sky generic map (G_FLAT => G_FLAT)
    port map (clk => clk, rst => rst, fs_start => fs_start, heading => heading,
              la_col => la_col, la_row => la_row, sky => sky);

  assert SCAN_LAT = 5 and SKY_LAT = 4 report "gpu_scanout: stage alignment" severity failure;

  process (clk)
    variable y, by, k : integer;
    variable bx : unsigned(10 downto 0);
    variable f : sflags_t;
    variable a, b, cur : c12_t;
    variable m : c12_t;
    variable s : unsigned(4 downto 0);
    variable x : natural range 0 to 2047;
    variable rr : runs_t;
  begin
    if rising_edge(clk) then
      -- -------------------------------------------------------- line setup
      if la_col = H_ACTIVE then
        if la_row = V_TOTAL - 1 then y := 0; else y := to_integer(la_row) + 1; end if;
        n_ok <= '0';
        n_base <= (others => '0');
        if y >= G_VIEW_TOP and y < G_VIEW_TOP + 2 * G_BH then
          n_ok <= '1';
          bx := to_unsigned(y - G_VIEW_TOP, 11);
          n_base <= faddr(0, to_integer(bx(8 downto 1)));
        end if;
        bx := to_unsigned(y, 11);
        n_rnd <= bx(0);
        n_strip <= '1' when y < G_VIEW_TOP else '0';
        rr := RZ;
        k := y - G_SIGHT_ROW0;
        if sight_on = '1' and k >= 0 and k < G_SIGHT_NROWS then
          for i in 0 to NR - 1 loop
            rr(i).lo := G_SIGHT_RUNS(k, 3 * i);
            rr(i).hi := G_SIGHT_RUNS(k, 3 * i + 1);
            rr(i).gold := '1' when G_SIGHT_RUNS(k, 3 * i + 2) = 1 else '0';
          end loop;
        end if;
        n_runs <= rr;
      end if;
      if la_col = H_TOTAL - 1 then
        c_ok <= n_ok; c_base <= n_base; c_rnd <= n_rnd; c_runs <= n_runs; c_strip <= n_strip;
      end if;

      -- -------------------------------------------------------- S0
      f := SZ;
      rd_en <= '0';
      if la_col < H_ACTIVE then
        x := to_integer(la_col);
        f.odd := la_col(0);
        f.strip := c_strip;
        bx := shift_right(la_col + 1, 1);
        if bx >= G_BW then
          f.last := '1';
        elsif c_ok = '1' then
          rd_en <= '1';
          rd_addr <= c_base + resize(bx, 17);
        end if;
        for i in 0 to NR - 1 loop
          if x >= c_runs(i).lo and x < c_runs(i).hi then
            if c_runs(i).gold = '1' then f.gold := '1'; else f.edge := '1'; end if;
          end if;
        end loop;
      end if;
      sp(1) <= f;
      sp(2 to 4) <= sp(1 to 3);
      rnd_d <= c_rnd & rnd_d(1 to 3);

      -- -------------------------------------------------------- S4
      f := sp(4);
      cur := sr_data;
      if front_valid = '0' then cur := to_unsigned(G_KEY, 12); end if;
      prev <= cur;
      if f.odd = '1' then a := prev; else a := cur; end if;
      if a = G_KEY then a := sky; end if;
      if f.odd = '1' then
        b := cur;
        if b = G_KEY or f.last = '1' then b := sky; end if;
        for ch in 0 to 2 loop
          s := resize(a(4 * ch + 3 downto 4 * ch), 5) + resize(b(4 * ch + 3 downto 4 * ch), 5);
          if rnd_d(4) = '1' then s := s + 1; end if;
          m(4 * ch + 3 downto 4 * ch) := s(4 downto 1);
        end loop;
      else
        m := a;
      end if;
      if f.strip = '1' then
        m := sky;                                  -- the strip (Stage 5c, R117): the sky alone
      end if;
      if f.gold = '1' then
        m := to_unsigned(G_SIGHT_GOLD, 12);
      elsif f.edge = '1' then
        m := to_unsigned(G_SIGHT_EDGE, 12);
      end if;
      o <= m;
    end if;
  end process;

  sr_en <= rd_en;
  sr_addr <= rd_addr;
  ext_scene <= o;
end architecture;
