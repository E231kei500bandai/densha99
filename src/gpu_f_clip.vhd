-- gpu_clip: the near clip of one triangle with one or two vertices in front
-- (architecture §7b; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals geom.clip_near (Sutherland-Hodgman against z >= Z_NEAR, the point computed
-- from the edge's inside vertex toward its outside one: t = udiv((z_in - Z_NEAR) << 16,
-- z_in - z_out) and four floor lerps) and the projection engine.draw_instances gives
-- the polygon: an inside vertex keeps its cached sx, sy, rz (the same rz_of and
-- project); a new vertex has z = Z_NEAR, so rz = 2^30 / Z_NEAR = 2^19 and
-- project gives sx = CXB*16 + 4x, sy = HZB*16 - 4y. Boundary: the polygon's 3 or 4
-- projected vertices (pv, n4), whose fan (0, 1, 2), (0, 2, 3) is what setup gets.
--
-- Cycles: COST.clip = 20 per crossing edge, and a triangle with one or two vertices in
-- front has exactly two: 40. start is cycle 0 (the two divides start), the quotients
-- arrive at cycle 18, the four lerps of each edge issue on the two clip multipliers in
-- cycles 18 .. 21, the polygon is registered by cycle 24, done is high in cycle 39.
-- The two divides run side by side (two dividers; the twin's charge is unchanged).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_clip is
  port (
    clk   : in  std_logic;
    start : in  std_logic;
    vin   : in  vtx3_t;               -- in the mirror order
    done  : out std_logic;
    pv    : out vtx4_t;               -- the polygon, projected
    n4    : out std_logic             -- 4 vertices (two triangles), else 3
  );
end entity;

architecture rtl of gpu_clip is
  constant NB : natural := G_CAM_Z_BITS + G_CLIP_T_BITS + 1;   -- 37
  constant QB : natural := G_CLIP_T_BITS + 1;                  -- 17
  constant DB : natural := G_CAM_Z_BITS + 1;                   -- 21
  signal v : vtx3_t := (others => VTX_ZERO);
  signal c : natural range 0 to 63 := 63;
  -- the two crossing edges: their inside and outside vertex
  type ve_t is array (0 to 1) of natural range 0 to 2;
  signal ein, eout : ve_t := (others => 0);
  signal eidx : ve_t := (others => 0);                         -- edge i (from vertex i)
  signal d_st : std_logic := '0';
  type n_t is array (0 to 1) of unsigned(NB - 1 downto 0);
  type d_t is array (0 to 1) of unsigned(DB - 1 downto 0);
  type q_t is array (0 to 1) of unsigned(QB - 1 downto 0);
  signal dn : n_t := (others => (others => '0'));
  signal dd : d_t := (others => (others => '1'));
  signal dq : q_t;
  signal dr : d_t;
  signal ddone : std_logic_vector(0 to 1);
  -- lerps
  signal ma, mb : signed(G_CAM_X_BITS downto 0) := (others => '0');   -- deltas (<= s19)
  signal mt : signed(QB downto 0) := (others => '0');
  signal pa, pb : signed(G_CAM_X_BITS + QB + 1 downto 0);
  type nv_t is array (0 to 1) of vtx_t;
  signal nvx : nv_t := (others => VTX_ZERO);
  signal t_r : q_t := (others => (others => '0'));
  signal poly : vtx4_t := (others => VTX_ZERO);
  signal four : std_logic := '0';
  type nxt_t is array (0 to 2) of natural range 0 to 2;
  constant NXT : nxt_t := (1, 2, 0);                  -- the edge from vertex i ends at NXT(i)
begin
  g_div : for k in 0 to 1 generate
    u_d : entity work.gpu_div generic map (NB => NB, DB => DB, QB => QB)
      port map (clk => clk, start => d_st, n => dn(k), d => dd(k), done => ddone(k),
                q => dq(k), r => dr(k));
  end generate;
  u_ma : entity work.gpu_mul generic map (AW => G_CAM_X_BITS + 1, BW => QB + 1)
    port map (clk => clk, en => '1', a => ma, b => mt, p => pa);
  u_mb : entity work.gpu_mul generic map (AW => G_CAM_X_BITS + 1, BW => QB + 1)
    port map (clk => clk, en => '1', a => mb, b => mt, p => pb);

  -- divider operands from the registered triangle (valid from cycle 1; d_st is high in 1)
  process (v, ein, eout)
  begin
    for k in 0 to 1 loop
      dn(k) <= shift_left(resize(unsigned(v(ein(k)).z - G_Z_NEAR), NB), G_CLIP_T_BITS);
      dd(k) <= resize(unsigned(resize(v(ein(k)).z, DB) - resize(v(eout(k)).z, DB)), DB);
    end loop;
  end process;

  done <= '1' when c = 39 else '0';
  pv <= poly;
  n4 <= four;

  process (clk)
    variable k : natural range 0 to 2;
    variable e : natural range 0 to 2;
    variable a, b : vtx_t;
    variable lx, ly, lu, lv : integer;
    variable p : vtx4_t;
    variable n : natural range 0 to 4;
  begin
    if rising_edge(clk) then
      d_st <= '0';
      if start = '1' then
        -- cycle 0: the triangle and its two crossing edges
        v <= vin;
        e := 0;
        for i in 0 to 2 loop
          a := vin(i);
          b := vin(NXT(i));
          if a.front /= b.front then
            eidx(e) <= i;
            if a.front = '1' then
              ein(e) <= i; eout(e) <= NXT(i);
            else
              ein(e) <= NXT(i); eout(e) <= i;
            end if;
            if e < 1 then e := e + 1; end if;
          end if;
        end loop;
        d_st <= '1';
        c <= 1;
      elsif c < 39 then
        c <= c + 1;
      elsif c = 39 then
        c <= 63;
      end if;

      -- the dividers start in cycle 1 and are done in cycle 1 + QB + 1 = 19
      if ddone(0) = '1' then
        t_r <= dq;
      end if;
      -- lerp issue: cycle 20 x, y of edge 0; 21 u, v of edge 0; 22, 23 edge 1
      if c >= 20 and c <= 23 then
        if c < 22 then k := 0; else k := 1; end if;
        a := v(ein(k)); b := v(eout(k));
        mt <= signed(resize(t_r(k), QB + 1));
        if c = 20 or c = 22 then
          ma <= resize(b.x, ma'length) - resize(a.x, ma'length);
          mb <= resize(b.y, mb'length) - resize(a.y, mb'length);
        else
          ma <= signed(resize(b.u, ma'length)) - signed(resize(a.u, ma'length));
          mb <= signed(resize(b.v, mb'length)) - signed(resize(a.v, mb'length));
        end if;
      end if;
      -- products of the operands registered in cycle c arrive in c + 2 (+1 register)
      if c = 23 or c = 25 then
        if c = 23 then k := 0; else k := 1; end if;
        a := v(ein(k));
        nvx(k).x <= a.x + resize(shift_right(pa, G_CLIP_T_BITS), G_CAM_X_BITS);
        nvx(k).y <= a.y + resize(shift_right(pb, G_CLIP_T_BITS), G_CAM_Y_BITS);
        nvx(k).z <= to_signed(G_Z_NEAR, G_CAM_Z_BITS);
      end if;
      if c = 24 or c = 26 then
        if c = 24 then k := 0; else k := 1; end if;
        a := v(ein(k));
        nvx(k).u <= unsigned(signed(a.u) + resize(shift_right(pa, G_CLIP_T_BITS), G_UV_BITS));
        nvx(k).v <= unsigned(signed(a.v) + resize(shift_right(pb, G_CLIP_T_BITS), G_UV_BITS));
      end if;
      -- cycle 27: the polygon, projected
      if c = 27 then
        n := 0;
        for i in 0 to 2 loop
          if v(i).front = '1' then
            p(n) := v(i);
            n := n + 1;
          end if;
          for j in 0 to 1 loop
            if eidx(j) = i then
              p(n) := nvx(j);
              p(n).sx := to_signed(G_CXB * 16, G_SCREEN_BITS) + shift_left(resize(nvx(j).x, G_SCREEN_BITS), 2);
              p(n).sy := to_signed(G_HZB * 16, G_SCREEN_BITS) - shift_left(resize(nvx(j).y, G_SCREEN_BITS), 2);
              p(n).rz := to_unsigned(2 ** (G_RZ_NUM_LOG2 - 11), G_RZ_BITS);
              p(n).ok := '1'; p(n).front := '1';
              n := n + 1;
            end if;
          end loop;
        end loop;
        if n = 4 then four <= '1'; else four <= '0'; p(3) := VTX_ZERO; end if;
        poly <= p;
      end if;
    end if;
  end process;
end architecture;
