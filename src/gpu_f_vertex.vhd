-- gpu_vertex: one instance's instance stage and vertex pipeline, into the vertex cache
-- (architecture §7b; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals, per vertex of the instance's model: geom.vertices (mirror, yaw by the
-- relative angle with units.rot, translate), geom.saturate_x for the ground models
-- (model record SAT), geom.in_formats, the near flag z >= Z_NEAR, units.udiv_vec
-- (gpu_div_rz), geom.project with x, y and rz forced to 0 for a vertex not kept, and
-- engine.line_offsets for a line model (model record LINE). Boundary: the vertex cache
-- entry (vtx_t) written at the vertex's index, and its two flags (ok, front) written
-- earlier into the flag array the triangle fetch reads.
--
-- Cycles, as COST charges them: start is the instance stage's first cycle; it takes
-- COST.instance = 8 (model record, the yaw pair from gpu_trig); then the vertex phase
-- takes nv + COST.vertex_latency = nv + 40: vertex i is issued in its cycle i, its
-- flags written in cycle i + 8, its entry in i + 33 (a line model's group of four in
-- i + 34 .. i + 37 after the group's last vertex). done is high in the vertex phase's last
-- cycle; fetch_go is high in its cycle nv + 8, after every flag is written.
-- Longest-path candidate (H2c): the line group's offsets (a 22-bit compare of |dx|
-- with |dy|, then two adds per vertex) are computed from registered projections into
-- gout and written one entry a cycle; the yaw sums are registered (x6, z6) before the
-- format compares.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_vertex is
  generic (G_FLAT : boolean := false);
  port (
    clk      : in  std_logic;
    rst      : in  std_logic := '0';     -- one reset for every block (arch. §1 rule 2)
    start    : in  std_logic;
    inst     : in  inst_t;
    inst_busy, vert_busy : out std_logic;
    done     : out std_logic;
    fetch_go : out std_logic;
    -- the vertex cache and its flag array
    c_we     : out std_logic;
    c_wa     : out unsigned(8 downto 0);
    c_wd     : out vtx_t;
    f_we     : out std_logic;
    f_wa     : out unsigned(8 downto 0);
    f_ok, f_front : out std_logic
  );
end entity;

architecture rtl of gpu_vertex is
  constant RZ_LAT : natural := 21;
  type st_t is (S_IDLE, S_INST, S_VERT);
  signal st : st_t := S_IDLE;
  signal cnt : natural range 0 to 511 := 0;
  signal ins : inst_t := INST_ZERO;
  signal vbase : unsigned(10 downto 0) := (others => '0');
  signal nv : natural range 0 to 511 := 0;
  signal sat, line : std_logic := '0';
  signal t_v, t_vo : std_logic := '0';
  signal sn, cs : trig_t;
  signal sin_r, cos_r : trig_t := (others => '0');

  -- the ROM
  signal r_re : std_logic := '0';
  signal r_a : unsigned(10 downto 0) := (others => '0');
  signal r_d : std_logic_vector(87 downto 0);
  -- pipeline (index = cycles after issue)
  signal v : std_logic_vector(1 to 36) := (others => '0');
  type idx_a is array (1 to 36) of unsigned(8 downto 0);
  signal vi : idx_a := (others => (others => '0'));
  -- i + 3: the ROM word; yaw products
  signal mx_s, mz_s : signed(G_MODEL_BITS - 1 downto 0);
  signal pxc, pzs, pzc, pxs : signed(G_MODEL_BITS + G_TRIG_BITS - 1 downto 0);
  type s18_a is array (4 to 6) of signed(G_MODEL_BITS - 1 downto 0);
  signal my : s18_a := (others => (others => '0'));
  type uvw_a is array (4 to 31) of std_logic_vector(33 downto 0);   -- u, v, sdx
  signal uvs : uvw_a := (others => (others => '0'));
  -- i + 6, i + 7
  signal x6, y6, z6 : signed(G_VTX_SUM_BITS - 1 downto 0) := (others => '0');
  type cx_a is array (7 to 31) of signed(G_CAM_X_BITS - 1 downto 0);
  type cy_a is array (7 to 31) of signed(G_CAM_Y_BITS - 1 downto 0);
  type cz_a is array (7 to 31) of signed(G_CAM_Z_BITS - 1 downto 0);
  signal cx : cx_a := (others => (others => '0'));
  signal cy : cy_a := (others => (others => '0'));
  signal cz : cz_a := (others => (others => '0'));
  type fl_a is array (7 to 31) of std_logic;
  signal okv, frv : fl_a := (others => '0');
  signal z_in : unsigned(G_CAM_Z_BITS - 2 downto 0) := (others => '0');
  signal rz_vo : std_logic;
  signal rz_q : rz_t;
  -- i + 28 .. i + 31: projection
  signal pa_x, pa_y : signed(G_CAM_X_BITS - 1 downto 0) := (others => '0');
  signal pb : signed(G_RZ_BITS downto 0) := (others => '0');
  signal ppx, ppy : signed(G_CAM_X_BITS + G_RZ_BITS downto 0);
  type rz_a is array (29 to 31) of rz_t;
  signal rzv : rz_a := (others => (others => '0'));
  signal e31 : vtx_t := VTX_ZERO;
  signal sdx31 : signed(1 downto 0) := (others => '0');
  -- the line group
  signal grp : vtx4_t := (others => VTX_ZERO);
  type sdx4_t is array (0 to 3) of signed(1 downto 0);
  signal gsdx : sdx4_t := (others => (others => '0'));
  signal gout : vtx4_t := (others => VTX_ZERO);
  signal gidx : unsigned(8 downto 0) := (others => '0');   -- the group's first index
  signal gw : natural range 0 to 4 := 4;                   -- entries of gout still to write
begin
  u_trig : entity work.gpu_trig generic map (G_FLAT => G_FLAT)
    port map (clk => clk, v_in => t_v, a => ins.rel, v_out => t_vo, sin => sn, cos => cs);
  u_rom : entity work.gpu_mem_mvert generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => r_re, ra0 => r_a, rd0 => r_d);

  -- i + 3: mirror, then the four yaw products (latency 2)
  mx_s <= -signed(r_d(87 downto 70)) when ins.mirror = '1' else signed(r_d(87 downto 70));
  mz_s <= signed(r_d(51 downto 34));
  u_m0 : entity work.gpu_mul generic map (AW => G_MODEL_BITS, BW => G_TRIG_BITS)
    port map (clk => clk, en => '1', a => mx_s, b => cos_r, p => pxc);
  u_m1 : entity work.gpu_mul generic map (AW => G_MODEL_BITS, BW => G_TRIG_BITS)
    port map (clk => clk, en => '1', a => mz_s, b => sin_r, p => pzs);
  u_m2 : entity work.gpu_mul generic map (AW => G_MODEL_BITS, BW => G_TRIG_BITS)
    port map (clk => clk, en => '1', a => mz_s, b => cos_r, p => pzc);
  u_m3 : entity work.gpu_mul generic map (AW => G_MODEL_BITS, BW => G_TRIG_BITS)
    port map (clk => clk, en => '1', a => mx_s, b => sin_r, p => pxs);

  -- i + 7 .. i + 28: rz
  u_rz : entity work.gpu_div_rz port map (clk => clk, v_in => v(8), z_in => z_in,
                                          v_out => rz_vo, rz_out => rz_q);
  -- i + 28: projection products (latency 2)
  u_px : entity work.gpu_mul generic map (AW => G_CAM_X_BITS, BW => G_RZ_BITS + 1)
    port map (clk => clk, en => '1', a => pa_x, b => pb, p => ppx);
  u_py : entity work.gpu_mul generic map (AW => G_CAM_X_BITS, BW => G_RZ_BITS + 1)
    port map (clk => clk, en => '1', a => pa_y, b => pb, p => ppy);
  pa_x <= cx(28) when okv(28) = '1' and frv(28) = '1' else (others => '0');
  pa_y <= resize(cy(28), G_CAM_X_BITS) when okv(28) = '1' and frv(28) = '1' else (others => '0');
  pb <= signed('0' & rz_q) when okv(28) = '1' and frv(28) = '1' else (others => '0');

  inst_busy <= '1' when st = S_INST or (st = S_IDLE and start = '1') else '0';
  vert_busy <= '1' when st = S_VERT else '0';
  done <= '1' when st = S_VERT and cnt = nv + G_COST_VERTEX_LATENCY - 1 else '0';
  fetch_go <= '1' when st = S_VERT and cnt = nv + 8 else '0';

  process (clk)
    variable xs, zs : signed(G_MODEL_BITS + G_TRIG_BITS downto 0);
    variable xw : signed(G_VTX_SUM_BITS - 1 downto 0);
    variable ok : std_logic;
    variable e : vtx_t;
    variable g : vtx4_t;
    variable dxl, dyl : signed(G_SCREEN_BITS downto 0);
    variable steep : boolean;
    variable outv, cap : integer;
    constant LX : integer := 2 ** (G_CAM_X_BITS - 1);
    constant LY : integer := 2 ** (G_CAM_Y_BITS - 1);
    constant LZ : integer := 2 ** (G_CAM_Z_BITS - 1);
  begin
    if rising_edge(clk) then
      t_v <= '0';
      r_re <= '0';
      case st is
        when S_IDLE =>
          if start = '1' then
            -- instance stage cycle 0: the list entry, the model record, the yaw pair
            ins <= inst;
            vbase <= to_unsigned(G_MREC_VBASE(to_integer(inst.model)), 11);
            nv <= G_MREC_NV(to_integer(inst.model));
            if G_MREC_SAT(to_integer(inst.model)) = 1 then sat <= '1'; else sat <= '0'; end if;
            if G_MREC_LINE(to_integer(inst.model)) = 1 then line <= '1'; else line <= '0'; end if;
            t_v <= '1';
            cnt <= 1;
            st <= S_INST;
          end if;
        when S_INST =>
          if t_vo = '1' then
            sin_r <= sn; cos_r <= cs;
          end if;
          if cnt = G_COST_INSTANCE - 1 then
            cnt <= 0;
            st <= S_VERT;
          else
            cnt <= cnt + 1;
          end if;
        when S_VERT =>
          if cnt < nv then
            r_re <= '1';
            r_a <= vbase + cnt;
          end if;
          if cnt = nv + G_COST_VERTEX_LATENCY - 1 then
            st <= S_IDLE;
            cnt <= 0;
          else
            cnt <= cnt + 1;
          end if;
      end case;

      -- the pipeline: v(k) marks a vertex k cycles after its issue cycle
      if st = S_VERT and cnt < nv then v(1) <= '1'; else v(1) <= '0'; end if;
      vi(1) <= to_unsigned(cnt, 10)(8 downto 0);
      for k in 2 to 36 loop
        v(k) <= v(k - 1);
        vi(k) <= vi(k - 1);
      end loop;
      -- i + 3 -> 4: y, u, v, sdx wait for the yaw
      my(4) <= signed(r_d(69 downto 52));
      my(5) <= my(4);
      my(6) <= my(5);
      uvs(4) <= r_d(33 downto 0);
      for k in 5 to 31 loop
        uvs(k) <= uvs(k - 1);
      end loop;
      -- i + 5 -> 6: rotate (floor >> 14) and translate
      xs := resize(pxc, xs'length) + resize(pzs, xs'length);
      zs := resize(pzc, zs'length) - resize(pxs, zs'length);
      x6 <= resize(shift_right(xs, G_TRIG_FRAC), G_VTX_SUM_BITS) + resize(ins.tx, G_VTX_SUM_BITS);
      z6 <= resize(shift_right(zs, G_TRIG_FRAC), G_VTX_SUM_BITS) + resize(ins.tz, G_VTX_SUM_BITS);
      y6 <= resize(my(5), G_VTX_SUM_BITS) + resize(ins.ty, G_VTX_SUM_BITS);
      -- i + 6 -> 7: saturate (ground), the format and near flags
      xw := x6;
      if sat = '1' then
        if xw < -LX then xw := to_signed(-LX, xw'length); end if;
        if xw > LX - 1 then xw := to_signed(LX - 1, xw'length); end if;
      end if;
      if xw >= -LX and xw < LX and y6 >= -LY and y6 < LY and z6 >= -LZ and z6 < LZ then
        ok := '1';
      else
        ok := '0';
      end if;
      okv(7) <= ok;
      if z6 >= G_Z_NEAR then frv(7) <= '1'; else frv(7) <= '0'; end if;
      cx(7) <= resize(xw, G_CAM_X_BITS);
      cy(7) <= resize(y6, G_CAM_Y_BITS);
      cz(7) <= resize(z6, G_CAM_Z_BITS);
      if ok = '1' and z6 >= G_Z_NEAR then
        z_in <= unsigned(z6(G_CAM_Z_BITS - 2 downto 0));
      else
        z_in <= to_unsigned(G_Z_NEAR, z_in'length);       -- a vertex not kept: rz unused
      end if;
      for k in 8 to 31 loop
        okv(k) <= okv(k - 1); frv(k) <= frv(k - 1);
        cx(k) <= cx(k - 1); cy(k) <= cy(k - 1); cz(k) <= cz(k - 1);
      end loop;
      -- i + 28 -> 29 .. 31: rz kept, then the projection
      if okv(28) = '1' and frv(28) = '1' then rzv(29) <= rz_q; else rzv(29) <= (others => '0'); end if;
      rzv(30) <= rzv(29);
      rzv(31) <= rzv(30);
      e.sx := to_signed(G_CXB * 16, G_SCREEN_BITS) + resize(shift_right(ppx, G_PROJ_SHIFT), G_SCREEN_BITS);
      e.sy := to_signed(G_HZB * 16, G_SCREEN_BITS) - resize(shift_right(ppy, G_PROJ_SHIFT), G_SCREEN_BITS);
      e.rz := rzv(30);
      e.x := cx(30); e.y := cy(30); e.z := cz(30);
      e.u := unsigned(uvs(30)(33 downto 18));
      e.v := unsigned(uvs(30)(17 downto 2));
      e.ok := okv(30); e.front := frv(30);
      e31 <= e;
      sdx31 <= signed(uvs(30)(1 downto 0));

      -- the line group: the fourth vertex completes it at i + 31
      c_we <= '0';
      if line = '0' then
        if v(32) = '1' then
          c_we <= '1'; c_wa <= vi(32); c_wd <= e31;
        end if;
      else
        -- the last group's four writes (a group completing now restarts gw below:
        -- groups complete four cycles apart, so the fourth write is this cycle's)
        if gw < 4 then
          c_we <= '1';
          c_wa <= gidx + gw;
          c_wd <= gout(gw);
          gw <= gw + 1;
        end if;
        if v(32) = '1' then
          g := grp;
          g(to_integer(vi(32)(1 downto 0))) := e31;
          grp <= g;
          gsdx(to_integer(vi(32)(1 downto 0))) <= sdx31;
          if vi(32)(1 downto 0) = "11" then
            -- engine.line_offsets on (a-, a+, b+, b-)
            dxl := resize(g(2).sx, dxl'length) - resize(g(0).sx, dxl'length);
            dyl := resize(g(2).sy, dyl'length) - resize(g(0).sy, dyl'length);
            steep := abs(dxl) < abs(dyl);
            if (steep and dyl >= 0) or (not steep and dxl >= 0) then
              outv := G_LINE_HALF;
            else
              outv := -G_LINE_HALF;
            end if;
            for k in 0 to 3 loop
              if k < 2 then cap := -outv; else cap := outv; end if;
              if k = 3 then
                -- the fourth's sdx is arriving now
                if steep then
                  g(k).sx := g(k).sx + to_integer(sdx31) * G_LINE_HALF;
                  g(k).sy := g(k).sy + cap;
                else
                  g(k).sy := g(k).sy + to_integer(sdx31) * G_LINE_HALF;
                  g(k).sx := g(k).sx + cap;
                end if;
              else
                if steep then
                  g(k).sx := g(k).sx + to_integer(gsdx(k)) * G_LINE_HALF;
                  g(k).sy := g(k).sy + cap;
                else
                  g(k).sy := g(k).sy + to_integer(gsdx(k)) * G_LINE_HALF;
                  g(k).sx := g(k).sx + cap;
                end if;
              end if;
            end loop;
            gout <= g;
            gidx <= vi(32) - 3;
            gw <= 0;
          end if;
        end if;
      end if;

      -- the flags at i + 7
      f_we <= v(7);
      f_wa <= vi(7);
      -- reset (ruling R71: one reset for every block): back to idle, nothing of the
      -- old job runs on
      if rst = '1' then
        st <= S_IDLE;
      end if;
    end if;
  end process;
  f_ok <= okv(7);
  f_front <= frv(7);
end architecture;
