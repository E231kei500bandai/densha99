-- gpu_pkg: hand-written types, widths and combinational helpers of the 3D engine
-- (architecture §7b, ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point:
-- none. Every number comes from gpu_const_pkg (generated from tools/densha/gpu/).
--
-- Functions here are combinational pieces the pipelines register around. Equals,
-- function by function (the boundary is each function's return value):
--   bitlen       units.bitlen_vec      priority encoder, position of the top one + 1
--   depth_code   units.depth_code      12-bit depth of the true 1/w = iw * 2^-s
--   rec_index    units.pixel_reciprocal the ROM index m - 2048 and the exponent e
--   sat_s        hw width checks        a signed value saturated to a narrower format

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;

package gpu_pkg is

  subtype iw_t    is unsigned(G_IW_BITS - 1 downto 0);          -- interpolated 1/w, 20 bits
  subtype depth_t is unsigned(G_DEPTH_BITS - 1 downto 0);       -- stored depth code, 12 bits
  subtype rz_t    is unsigned(G_RZ_BITS - 1 downto 0);          -- floor(2^30 / z), 20 bits
  subtype c12_t   is unsigned(G_COLOUR_BITS - 1 downto 0);      -- RGB444
  subtype yaw_t   is unsigned(G_YAW_LOG2 - 1 downto 0);         -- 4,096 steps a turn
  subtype trig_t  is signed(G_TRIG_BITS - 1 downto 0);          -- Q1.14
  subtype faddr_t is unsigned(16 downto 0);                     -- buffer word 0 .. 83,999

  -- ---------------------------------------------------------------- raster record
  -- What gpu_setup hands gpu_raster (tests/vhdl/gpu1b_vec.py raster_record builds
  -- the same from the twin's Setup): the edge DDAs as raster.edge_px starts them,
  -- the left edge's row-start values as raster.row_starts forms them, the column-0
  -- walker and the per-pixel step. Accumulators are ACC_BITS two's complement;
  -- the row-start sums wrap there exactly as the hardware's adders do, and the
  -- value at every covered pixel fits (the twin checks ACC_BITS).
  subtype acc_t  is signed(G_ACC_BITS - 1 downto 0);
  type acc3_t is array (0 to 2) of acc_t;
  subtype eq_t   is signed(G_SCREEN_BITS + 2 downto 0);       -- edge pixel index, step
  subtype er_t   is unsigned(G_SCREEN_BITS + 5 downto 0);     -- remainder, D = dy << 4
  type edge_t is record
    q  : eq_t;
    r  : er_t;
    qs : eq_t;
    rs : er_t;
    d  : er_t;
  end record;
  type rstart_t is record
    e, s0, s1 : acc3_t;
  end record;
  subtype row_t is unsigned(7 downto 0);                      -- 0 .. BH
  type rrec_t is record
    first, mid, fin : row_t;                                  -- rows first .. fin - 1
    b_right : std_logic;                                      -- B right of A -> C: left is long
    l, s1, s2 : edge_t;                                       -- A -> C, A -> B, B -> C (from mid)
    e1, e2 : rstart_t;                                        -- the left segments
    col0, cstep, pstep : acc3_t;                              -- column 0 at first, + 16 gy, + 16 gx
  end record;
  -- what gpu_pixel keeps for one triangle
  subtype uw_t is signed(G_UW_BITS - 1 downto 0);
  type pconst_t is record
    lo_iw, hi_iw : iw_t;
    lo_uw, hi_uw, lo_vw, hi_vw : uw_t;
    s     : unsigned(4 downto 0);
    lod   : unsigned(2 downto 0);
    tex   : unsigned(5 downto 0);
    shade : unsigned(3 downto 0);
    cut, emit : std_logic;
  end record;

  -- ---------------------------------------------------------------- front end
  subtype scr_t is signed(G_SCREEN_BITS - 1 downto 0);        -- sx, sy (4 subpixel bits)
  subtype uv_t  is unsigned(G_UV_BITS - 1 downto 0);
  -- an instance as the list holds it (scene.list_entry, geom.instance_offset)
  type inst_t is record
    model  : unsigned(G_MODEL_ID_BITS - 1 downto 0);
    tx     : signed(G_LIST_X_BITS - 1 downto 0);
    ty     : signed(G_CAM_Y_BITS - 1 downto 0);
    tz     : signed(G_LIST_Z_BITS - 1 downto 0);
    rel    : yaw_t;
    mirror : std_logic;
    tone   : unsigned(1 downto 0);
  end record;
  -- a list entry: the instance, protected (ground, sleepers), its triangle bound
  type lent_t is record
    inst  : inst_t;
    prot  : std_logic;
    bound : natural range 0 to 2047;
  end record;
  -- cycles gpu_scene's prep takes (the camera pose; during the engine's clear)
  constant SCENE_PREP : natural := 16;
  -- a vertex-cache entry (resources.VCACHE_BITS = 150): projected and camera space
  type vtx_t is record
    sx, sy : scr_t;
    rz     : rz_t;
    x      : signed(G_CAM_X_BITS - 1 downto 0);
    y      : signed(G_CAM_Y_BITS - 1 downto 0);
    z      : signed(G_CAM_Z_BITS - 1 downto 0);
    u, v   : uv_t;
    ok, front : std_logic;
  end record;
  type vtx3_t is array (0 to 2) of vtx_t;
  type vtx4_t is array (0 to 3) of vtx_t;
  -- a triangle record of the fetch pipeline (engine.draw_instances' loop body)
  type tri_t is record
    idx   : unsigned(26 downto 0);           -- three cache indices, mirror order applied
    tex   : unsigned(5 downto 0);
    shade : unsigned(3 downto 0);            -- after the grass patch darkening
    flags : unsigned(3 downto 0);
    skip  : std_logic;                       -- not set up (cnt skipped)
    clip  : std_logic;                       -- 1 or 2 vertices in front: near clip first
  end record;

  -- the phase counters, in engine.phases' order (M3: the drawing phases)
  constant PH_INST  : natural := 0;
  constant PH_VERT  : natural := 1;
  constant PH_SKIP  : natural := 2;
  constant PH_CLIP  : natural := 3;
  constant PH_SETUP : natural := 4;
  constant PH_SPAN  : natural := 5;
  constant PH_PIX   : natural := 6;
  constant PH_DRAIN : natural := 7;
  subtype phcnt_t is natural range 0 to 2 ** 24 - 1;     -- (an unsigned array would make "&" ambiguous)
  type phcnts_t is array (0 to 7) of phcnt_t;
  -- the engine's job: every engine.phases entry (the draw's at E_DRAW + PH_*), and
  -- the stall a test generic adds, and the job's cycles in all
  constant E_CLEAR : natural := 0;
  constant E_SCENE : natural := 1;
  constant E_DROP  : natural := 2;
  constant E_DRAW  : natural := 3;
  constant E_STALL : natural := 11;
  constant E_TOTAL : natural := 12;
  subtype ecnt_t is natural range 0 to 2 ** 24 - 1;
  type ecnts_t is array (0 to 12) of ecnt_t;

  -- M5: scanline layers. Each takes a look-ahead beam (la_col, la_row) and shows the
  -- pixel at la_col LAT cycles after la_col is shown to it; line setup starts at
  -- la_col = 800 for the next row and commits at la_col = 1055.
  constant SKY_LAT  : natural := 4;      -- gpu_sky
  constant FACE_LAT : natural := 5;      -- gpu_face
  constant SCAN_LAT : natural := 5;      -- gpu_scanout (its sky included)

  constant ACC3_ZERO : acc3_t := (others => (others => '0'));
  constant EDGE_ZERO : edge_t := (q => (others => '0'), r => (others => '0'),
                                  qs => (others => '0'), rs => (others => '0'),
                                  d => (others => '1'));
  constant RSTART_ZERO : rstart_t := (e => ACC3_ZERO, s0 => ACC3_ZERO, s1 => ACC3_ZERO);
  constant RREC_ZERO : rrec_t := (first => (others => '0'), mid => (others => '0'),
                                  fin => (others => '0'), b_right => '0',
                                  l => EDGE_ZERO, s1 => EDGE_ZERO, s2 => EDGE_ZERO,
                                  e1 => RSTART_ZERO, e2 => RSTART_ZERO,
                                  col0 => ACC3_ZERO, cstep => ACC3_ZERO, pstep => ACC3_ZERO);
  constant VTX_ZERO : vtx_t := (sx => (others => '0'), sy => (others => '0'), rz => (others => '0'),
                                x => (others => '0'), y => (others => '0'), z => (others => '0'),
                                u => (others => '0'), v => (others => '0'), ok => '0',
                                front => '0');
  constant INST_ZERO : inst_t := (model => (others => '0'), tx => (others => '0'),
                                  ty => (others => '0'), tz => (others => '0'),
                                  rel => (others => '0'), mirror => '0', tone => (others => '0'));
  constant LENT_ZERO : lent_t := (inst => (model => (others => '0'), tx => (others => '0'),
                                           ty => (others => '0'), tz => (others => '0'),
                                           rel => (others => '0'), mirror => '0',
                                           tone => (others => '0')),
                                  prot => '0', bound => 0);
  constant TRI_ZERO : tri_t := (idx => (others => '0'), tex => (others => '0'),
                                shade => (others => '0'), flags => (others => '0'),
                                skip => '1', clip => '0');
  constant PCONST_ZERO : pconst_t := (lo_iw => to_unsigned(1, G_IW_BITS),
                                      hi_iw => to_unsigned(1, G_IW_BITS),
                                      lo_uw => (others => '0'), hi_uw => (others => '0'),
                                      lo_vw => (others => '0'), hi_vw => (others => '0'),
                                      s => (others => '0'), lod => (others => '0'),
                                      tex => (others => '0'), shade => (others => '0'),
                                      cut => '0', emit => '0');

  -- bits for 0 .. x
  function ubits(x : natural) return positive;
  -- position of the leading one + 1 (0 for 0), over the low `n` bits of a
  function bitlen(a : unsigned; n : natural) return natural;
  function depth_code(iw : iw_t; s : natural) return depth_t;
  -- the reciprocal ROM index (m - 2048, 11 bits) and the exponent e of iw >= 1
  procedure rec_index(iw : in iw_t; idx : out unsigned(10 downto 0); e : out natural);
  -- the buffer word of (x, y): y * 400 + x by shift-adds
  function faddr(x : natural; y : natural) return faddr_t;
  -- the vertex cache and the fetch queue are stored as vectors (Vivado infers RAM
  -- from arrays of std_logic_vector, not reliably from arrays of records)
  constant VTX_BITS : natural := 2 * G_SCREEN_BITS + G_RZ_BITS + G_CAM_X_BITS + G_CAM_Y_BITS +
                                 G_CAM_Z_BITS + 2 * G_UV_BITS + 2;
  subtype vtxw_t is std_logic_vector(VTX_BITS - 1 downto 0);
  function vtx_pack(v : vtx_t) return vtxw_t;
  function vtx_unpack(w : vtxw_t) return vtx_t;
  constant TRI_BITS : natural := 27 + 6 + 4 + 4 + 2;
  subtype triw_t is std_logic_vector(TRI_BITS - 1 downto 0);
  function tri_pack(t : tri_t) return triw_t;
  function tri_unpack(w : triw_t) return tri_t;

end package;

package body gpu_pkg is

  function ubits(x : natural) return positive is
    variable n : positive := 1;
  begin
    while n < 31 and 2 ** n <= x loop
      n := n + 1;
    end loop;
    return n;
  end function;

  function bitlen(a : unsigned; n : natural) return natural is
    variable v : unsigned(a'length - 1 downto 0) := a;
  begin
    for k in n - 1 downto 0 loop
      if v(k) = '1' then
        return k + 1;
      end if;
    end loop;
    return 0;
  end function;

  -- units.depth_code: field = log2(iw) - s - DEPTH_E_BIAS, stored plus one; 8 mantissa
  -- bits below the leading one; code 1 for anything farther than the field's floor
  function depth_code(iw : iw_t; s : natural) return depth_t is
    variable e  : natural;
    variable ex : integer;
    variable m  : unsigned(G_IW_BITS - 1 downto 0);
    variable c  : depth_t;
  begin
    -- iw >= 1 on every pixel; 0 (an idle pipeline stage) is taken as 1
    e := maximum(bitlen(iw, G_IW_BITS), 1) - 1;
    ex := e - s - G_DEPTH_E_BIAS;
    if e >= G_DEPTH_MANT_BITS then
      m := shift_right(iw, e - G_DEPTH_MANT_BITS);
    else
      m := shift_left(iw, G_DEPTH_MANT_BITS - e);
    end if;
    if ex < 0 then
      return to_unsigned(1, G_DEPTH_BITS);
    end if;
    c := to_unsigned(ex + 1, G_DEPTH_BITS - G_DEPTH_MANT_BITS) & m(G_DEPTH_MANT_BITS - 1 downto 0);
    return c;
  end function;

  -- units.pixel_reciprocal: m is the 12-bit mantissa of iw rounded to nearest (iw
  -- shifted up when shorter), at most 4095; the ROM entry is REC_PIX[m - 2048]
  procedure rec_index(iw : in iw_t; idx : out unsigned(10 downto 0); e : out natural) is
    variable ee : natural;
    variable m  : unsigned(G_IW_BITS downto 0);
  begin
    ee := maximum(bitlen(iw, G_IW_BITS), 1) - 1;
    if ee >= 12 then
      m := shift_right(('0' & iw) + shift_left(to_unsigned(1, G_IW_BITS + 1), ee - 12), ee - 11);
    else
      m := shift_left('0' & iw, 11 - ee);
    end if;
    if m > 4095 then
      m := to_unsigned(4095, m'length);
    end if;
    idx := resize(m - 2048, 11);
    e := ee;
  end procedure;

  function faddr(x : natural; y : natural) return faddr_t is
    variable yy : faddr_t := to_unsigned(y, 17);
  begin
    return shift_left(yy, 8) + shift_left(yy, 7) + shift_left(yy, 4) + to_unsigned(x, 17);
  end function;

  function vtx_pack(v : vtx_t) return vtxw_t is
  begin
    return std_logic_vector(v.sx) & std_logic_vector(v.sy) & std_logic_vector(v.rz) &
           std_logic_vector(v.x) & std_logic_vector(v.y) & std_logic_vector(v.z) &
           std_logic_vector(v.u) & std_logic_vector(v.v) & v.ok & v.front;
  end function;

  function vtx_unpack(w : vtxw_t) return vtx_t is
    variable v : vtx_t;
    variable p : natural := VTX_BITS;
  begin
    v.sx := signed(w(p - 1 downto p - G_SCREEN_BITS)); p := p - G_SCREEN_BITS;
    v.sy := signed(w(p - 1 downto p - G_SCREEN_BITS)); p := p - G_SCREEN_BITS;
    v.rz := unsigned(w(p - 1 downto p - G_RZ_BITS)); p := p - G_RZ_BITS;
    v.x := signed(w(p - 1 downto p - G_CAM_X_BITS)); p := p - G_CAM_X_BITS;
    v.y := signed(w(p - 1 downto p - G_CAM_Y_BITS)); p := p - G_CAM_Y_BITS;
    v.z := signed(w(p - 1 downto p - G_CAM_Z_BITS)); p := p - G_CAM_Z_BITS;
    v.u := unsigned(w(p - 1 downto p - G_UV_BITS)); p := p - G_UV_BITS;
    v.v := unsigned(w(p - 1 downto p - G_UV_BITS)); p := p - G_UV_BITS;
    v.ok := w(1);
    v.front := w(0);
    return v;
  end function;

  function tri_pack(t : tri_t) return triw_t is
  begin
    return std_logic_vector(t.idx) & std_logic_vector(t.tex) & std_logic_vector(t.shade) &
           std_logic_vector(t.flags) & t.skip & t.clip;
  end function;

  function tri_unpack(w : triw_t) return tri_t is
    variable t : tri_t;
  begin
    t.idx := unsigned(w(42 downto 16));
    t.tex := unsigned(w(15 downto 10));
    t.shade := unsigned(w(9 downto 6));
    t.flags := unsigned(w(5 downto 2));
    t.skip := w(1);
    t.clip := w(0);
    return t;
  end function;

end package body;
