-- gpu_scene: the scene build of one frame (the candidate sequencer, the placement
-- pipeline, the instance list) and the drop rule (architecture §7b; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals scene.build (geom.pose, scene._place, geom.instance_offset, _visible, box_z,
-- tri_bound, list_entry) and scene.drop_to_limit. Boundary: the list entries the engine
-- draws, in list order, at head (one per adv), with heading the camera's yaw;
-- tests/vhdl/gpu1b_vec.record_scene gives the twin's. The cycles: COST.candidate per
-- candidate plus COST.scene_latency (ph_scene), COST.drop per entry scanned (ph_drop).
--
-- prep (during the engine's clear) latches pos, reads the camera's centreline entries,
-- interpolates the pose and looks up cos and sin of -heading, and readies the first
-- candidate: SCENE_PREP cycles. start is the scene phase's first cycle and must come
-- at least SCENE_PREP cycles after prep.
--
-- Candidates: one issued every 6 cycles while any is left, in scene.build's order
-- (ground ladder levels 0 and 1, each segment followed by its cap where an embankment
-- ends; the stop bar and marker of each stopping platform; sleepers; towers; wires;
-- the lineside ROM from the camera's bucket). Out-of-range distances are clamped out
-- of each category's range, so every issued candidate is one the twin counts. The
-- generator makes the next candidate in the 5 cycles after an issue.
-- Placement: a 22-stage pipeline (the age of a candidate, 0 at its issue; the list
-- write at age 21, so the phase is 6 n + 16 cycles). Resources by age, each used at
-- most once per 6-cycle slot: centreline ROM 0..3 (k, k+1 and the chord's two
-- entries); M0..M2 at 5 (pose); M3 at 7 (chord heading); trig at 8 (heading) and
-- 10 (relative yaw); M0, M1 at 13 (the offset across the track); M0..M3 at 15 (box)
-- and 16 (rotation into camera space); decisions at 20; the write at 21.
-- Drop: while the list's triangle bound is over G_LIMIT, one pass a list length (one
-- entry a cycle) drops the farthest unprotected entry. The list RAM's reads for the
-- first pass start in the scene's last 4 cycles (its latency), and every pass reads
-- the next while the last compares finish, so each cycle compares one entry.
-- Longest-path candidates (H2c): the visibility test (a 30-bit add, a constant
-- multiply by CXB as shift-adds and a compare) is registered at age 20 after the
-- rotation's sum at 19; the camera-space subtraction is split (x - cx at 8, + offset
-- at 16); the list's next-entry search walks one entry a cycle.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_scene is
  generic (
    G_FLAT  : boolean := false;
    G_LIMIT : natural := G_MAX_SETUP_TRIS;             -- test only: a lowered limit
    G_EMPTY : boolean := false;                         -- test only: every candidate invisible
    G_HEAD_SLOW : natural := 0;                         -- test only: a dropped entry walked in 1 + this
    G_EYE_H : integer := G_EYE_H_DEFAULT
  );
  port (
    clk      : in  std_logic;
    rst      : in  std_logic := '0';     -- one reset for every block (arch. §1 rule 2)
    prep     : in  std_logic;
    pos      : in  unsigned(23 downto 0);
    start    : in  std_logic;
    ph_scene : out std_logic;
    ph_drop  : out std_logic;
    done     : out std_logic;                          -- the last cycle of scene and drop
    heading  : out yaw_t;
    head     : out lent_t;                             -- the next entry to draw
    head_v   : out std_logic;
    fin      : out std_logic;                          -- no entry is left
    empty    : out std_logic;                          -- with done: the list is empty
    adv      : in  std_logic                           -- head taken
  );
end entity;

architecture rtl of gpu_scene is
  constant AGES : natural := 22;
  constant NPF : natural := G_STOP_LINES'length;
  subtype w_t is signed(27 downto 0);                  -- world and camera-space sums
  subtype d_t is signed(25 downto 0);                  -- route distances

  type cand_t is record
    v     : std_logic;
    last  : std_logic;
    d     : unsigned(23 downto 0);
    m     : natural range 0 to 63;
    dx    : signed(17 downto 0);
    dy    : signed(15 downto 0);
    yaw   : yaw_t;
    mir   : std_logic;
    tone  : unsigned(1 downto 0);
    chord : natural range 0 to 15;
    -- the pipeline's values
    dm    : unsigned(23 downto 0);
    x0, z0 : w_t;
    h0    : yaw_t;
    hm0   : yaw_t;
    xc, zc : w_t;                                      -- x - cx, z - cz
    h     : yaw_t;
    rel   : yaw_t;
    tx, tz : w_t;
    near, far : w_t;
    emit  : std_logic;
    bound : natural range 0 to 2047;
  end record;
  constant CAND_ZERO : cand_t := (v => '0', last => '0', d => (others => '0'), m => 0,
    dx => (others => '0'), dy => (others => '0'), yaw => (others => '0'), mir => '0',
    tone => (others => '0'), chord => 0, dm => (others => '0'), x0 => (others => '0'),
    z0 => (others => '0'), h0 => (others => '0'), hm0 => (others => '0'),
    xc => (others => '0'), zc => (others => '0'), h => (others => '0'), rel => (others => '0'),
    tx => (others => '0'), tz => (others => '0'), near => (others => '0'),
    far => (others => '0'), emit => '0', bound => 0);
  type pipe_t is array (1 to AGES - 1) of cand_t;
  signal pp : pipe_t := (others => CAND_ZERO);
  signal nxt : cand_t := CAND_ZERO;                    -- the next candidate (age 0 at issue)

  -- the camera
  signal p_pos : unsigned(23 downto 0) := (others => '0');
  signal pc : natural range 0 to 31 := 31;             -- prep cycle
  signal c_x0, c_z0 : w_t := (others => '0');
  signal c_h0 : yaw_t := (others => '0');
  signal cx, cz : w_t := (others => '0');
  signal ch : yaw_t := (others => '0');
  signal cc, sc : trig_t := (others => '0');           -- cos, sin of -heading

  -- the generator
  constant C_L0 : natural := 0;
  constant C_L1 : natural := 1;
  constant C_STOP : natural := 2;
  constant C_SLP : natural := 3;
  constant C_TWR : natural := 4;
  constant C_WIRE : natural := 5;
  constant C_LS : natural := 6;
  constant C_DONE : natural := 7;
  signal cat : natural range 0 to 7 := C_DONE;
  type rng_t is array (0 to 5) of d_t;
  signal rs, re : rng_t := (others => (others => '0'));   -- start, end (exclusive)
  signal gd : d_t := (others => '0');
  signal sub : natural range 0 to 1 := 0;
  signal pf : natural range 0 to 7 := 0;
  signal lsj : natural range 0 to 1023 := 0;
  signal ls_v : std_logic := '0';                      -- ls_rd holds entry lsj
  signal ls_wait : natural range 0 to 7 := 0;
  signal gen_on : std_logic := '0';

  -- the scene phase
  signal sc_on, iss_on, ending : std_logic := '0';
  signal slot : natural range 0 to 5 := 0;
  signal endc : natural range 0 to 15 := 0;
  signal dr_on : std_logic := '0';

  -- shared units
  signal cl_re : std_logic := '0';
  signal cl_ra : unsigned(9 downto 0) := (others => '0');
  signal cl_rd : std_logic_vector(61 downto 0);
  signal ls_re : std_logic := '0';
  signal ls_ra : unsigned(9 downto 0) := (others => '0');
  signal ls_rd : std_logic_vector(71 downto 0);
  signal tg_v : std_logic := '0';
  signal tg_a : yaw_t := (others => '0');
  signal tg_vo : std_logic;
  signal tg_s, tg_c : trig_t;
  type ma_t is array (0 to 3) of signed(24 downto 0);
  type mb_t is array (0 to 3) of signed(17 downto 0);
  type mp_t is array (0 to 3) of signed(42 downto 0);
  signal mA : ma_t := (others => (others => '0'));
  signal mB : mb_t := (others => (others => '0'));
  signal mP : mp_t;

  -- the list
  signal l_we : std_logic := '0';
  signal l_wa : unsigned(8 downto 0) := (others => '0');
  signal l_wd : std_logic_vector(G_LIST_BITS - 1 downto 0) := (others => '0');
  signal l_re : std_logic := '0';
  signal l_ra : unsigned(8 downto 0) := (others => '0');
  signal l_rd : std_logic_vector(G_LIST_BITS - 1 downto 0);
  signal n : natural range 0 to 512 := 0;              -- entries written
  signal n_now : natural range 0 to 513;               -- with the one written this cycle
  signal total : natural range 0 to 2 ** 20 - 1 := 0;  -- their triangle bound
  signal keep : std_logic_vector(0 to 511) := (others => '1');
  -- the drop scan
  signal sa : natural range 0 to 511 := 0;             -- next address to read
  signal sk : natural range 0 to 511 := 0;             -- entry compared this cycle
  signal best : integer range -1 to 511 := -1;
  signal bz : signed(G_LIST_Z_BITS downto 0) := (others => '0');
  signal bb : natural range 0 to 2047 := 0;
  signal seen : natural range 0 to 2 := 0;
  signal i1, i2 : natural range 0 to 511 := 0;
  signal pf1, pf2 : lent_t := LENT_ZERO;
  signal scan_rd : std_logic := '0';
  -- the head
  signal h_r : lent_t := LENT_ZERO;
  signal h_v : std_logic := '0';
  signal h_fin : std_logic := '1';
  -- this cycle's decisions (combinational, for done)
  signal tot_now : natural range 0 to 2 ** 20 - 1;
  signal sc_last, dr_last : std_logic;
  signal sbest : integer range -1 to 511;
  signal sbz : signed(G_LIST_Z_BITS downto 0);
  signal sbb : natural range 0 to 2047;
  signal cur : natural range 0 to 512 := 0;
  signal srch : std_logic := '0';
  signal sidx : natural range 0 to 512 := 0;
  signal sdel : natural range 0 to G_HEAD_SLOW := 0;   -- G_HEAD_SLOW's extra cycles on an entry
  signal fwait : natural range 0 to 7 := 0;

  function hs(a : yaw_t) return integer is             -- geom.heading_signed
  begin
    if a(a'high) = '1' then return to_integer(a) - G_YAW_STEPS; else return to_integer(a); end if;
  end function;
  function shr(a : signed; k : natural) return w_t is  -- floor shift into w_t
  begin
    return resize(shift_right(a, k), w_t'length);
  end function;
  function pack(e : lent_t) return std_logic_vector is
  begin
    return std_logic_vector(e.inst.model) & std_logic_vector(e.inst.tx) &
           std_logic_vector(e.inst.ty) & std_logic_vector(e.inst.tz) &
           std_logic_vector(e.inst.rel) & e.inst.mirror & std_logic_vector(e.inst.tone) &
           e.prot & std_logic_vector(to_unsigned(e.bound, 11));
  end function;
  function unpack(w : std_logic_vector(G_LIST_BITS - 1 downto 0)) return lent_t is
    variable e : lent_t;
    variable p : natural := G_LIST_BITS;
  begin
    e.inst.model := unsigned(w(p - 1 downto p - 6)); p := p - 6;
    e.inst.tx := signed(w(p - 1 downto p - G_LIST_X_BITS)); p := p - G_LIST_X_BITS;
    e.inst.ty := signed(w(p - 1 downto p - G_CAM_Y_BITS)); p := p - G_CAM_Y_BITS;
    e.inst.tz := signed(w(p - 1 downto p - G_LIST_Z_BITS)); p := p - G_LIST_Z_BITS;
    e.inst.rel := unsigned(w(p - 1 downto p - G_YAW_LOG2)); p := p - G_YAW_LOG2;
    e.inst.mirror := w(p - 1); p := p - 1;
    e.inst.tone := unsigned(w(p - 1 downto p - 2)); p := p - 2;
    e.prot := w(p - 1); p := p - 1;
    e.bound := to_integer(unsigned(w(p - 1 downto p - 11)));
    return e;
  end function;
  -- the ground model of ladder level lvl at d
  function ground(lvl : natural; d : d_t) return natural is
    variable s : natural := to_integer(shift_right(d, G_SECTION_LOG2));
  begin
    if G_SECTIONS(s) = G_SEC_HOUSES then
      if G_CURVED(s) /= 0 then
        if lvl = 0 then return G_MID_GROUND0EA; else return G_MID_GROUND1EA; end if;
      else
        if lvl = 0 then return G_MID_GROUND0E; else return G_MID_GROUND1E; end if;
      end if;
    else
      assert G_CURVED(s) = 0 report "gpu_scene: a curved level section has no model" severity failure;
      if lvl = 0 then return G_MID_GROUND0F; else return G_MID_GROUND1F; end if;
    end if;
  end function;
  function cap_at(d : d_t) return boolean is
  begin
    return G_SECTIONS(to_integer(shift_right(d, G_SECTION_LOG2))) /= G_SEC_HOUSES and
           d >= 2 ** G_SECTION_LOG2 and
           G_SECTIONS(to_integer(shift_right(d - 1, G_SECTION_LOG2))) = G_SEC_HOUSES;
  end function;
  function grass(d : d_t; lg : natural) return unsigned is
    variable k : unsigned(25 downto 0) := unsigned(shift_right(d, lg));
  begin
    return resize(k xor shift_right(k, 2) xor shift_right(k, 5), 2);
  end function;
  function mk(d : d_t; m : natural; dx, dy : integer; yaw : natural; mir : std_logic;
              tone : unsigned(1 downto 0); chord : natural) return cand_t is
    variable c : cand_t := CAND_ZERO;
  begin
    c.v := '1'; c.d := unsigned(d(23 downto 0)); c.m := m;
    c.dx := to_signed(dx, 18); c.dy := to_signed(dy, 16); c.yaw := to_unsigned(yaw, G_YAW_LOG2);
    c.mir := mir; c.tone := tone; c.chord := chord;
    return c;
  end function;
  function cl_x(w : std_logic_vector) return w_t is
  begin
    return resize(signed(w(61 downto 37)), w_t'length);
  end function;
  function cl_z(w : std_logic_vector) return w_t is
  begin
    return resize(signed(w(36 downto 12)), w_t'length);
  end function;
  function cl_h(w : std_logic_vector) return yaw_t is
  begin
    return unsigned(w(11 downto 0));
  end function;
begin
  assert G_EYE_H = G_EYE_H_DEFAULT
    report "gpu_scene: the stop mark is generated for the default eye height only" severity failure;

  u_cl : entity work.gpu_mem_cl generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => cl_re, ra0 => cl_ra, rd0 => cl_rd);
  u_ls : entity work.gpu_mem_ls generic map (G_FLAT => G_FLAT)
    port map (clk => clk, re0 => ls_re, ra0 => ls_ra, rd0 => ls_rd);
  u_list : entity work.gpu_mem_list generic map (G_FLAT => G_FLAT)
    port map (clk => clk, we => l_we, wa => l_wa, wd => l_wd, re0 => l_re, ra0 => l_ra, rd0 => l_rd);
  u_trig : entity work.gpu_trig generic map (G_FLAT => G_FLAT)
    port map (clk => clk, v_in => tg_v, a => tg_a, v_out => tg_vo, sin => tg_s, cos => tg_c);
  g_m : for k in 0 to 3 generate
    u_m : entity work.gpu_mul generic map (AW => 25, BW => 18, LAT => 2)
      port map (clk => clk, en => '1', a => mA(k), b => mB(k), p => mP(k));
  end generate;

  -- the scene's last cycle (the last candidate's age 21) and the list total after it
  tot_now <= total + pp(21).bound when pp(21).v = '1' and pp(21).emit = '1' else total;
  sc_last <= '1' when sc_on = '1' and ending = '1' and endc = 0 else '0';
  -- the drop scan's compare this cycle: entry sk (data from the list RAM)
  process (l_rd, sk, keep, best, bz, bb)
    variable ent : lent_t;
    variable b : integer range -1 to 511;
    variable z : signed(G_LIST_Z_BITS downto 0);
    variable bv : natural range 0 to 2047;
  begin
    ent := unpack(l_rd);
    b := best; z := bz; bv := bb;
    if sk = 0 then
      b := -1; z := to_signed(-2 ** G_LIST_Z_BITS, G_LIST_Z_BITS + 1); bv := 0;
    end if;
    if keep(sk) = '1' and ent.prot = '0' and resize(ent.inst.tz, G_LIST_Z_BITS + 1) > z then
      b := sk; z := resize(ent.inst.tz, G_LIST_Z_BITS + 1); bv := ent.bound;
    end if;
    sbest <= b; sbz <= z; sbb <= bv;
  end process;
  dr_last <= '1' when dr_on = '1' and sk = n - 1 and total - sbb <= G_LIMIT else '0';
  done <= '1' when (sc_last = '1' and tot_now <= G_LIMIT) or dr_last = '1' else '0';

  ph_scene <= sc_on or start;                          -- start is the phase's first cycle
  ph_drop <= dr_on;
  heading <= ch;
  head <= h_r;
  head_v <= h_v;
  fin <= h_fin;
  -- the entries after this cycle's write: one term for the list (nn below) and for
  -- empty, so the tested non-empty lists exercise the term empty depends on
  n_now <= n + 1 when pp(21).v = '1' and pp(21).emit = '1' else n;
  -- no entry written and none being written in the scene's last cycle
  empty <= '1' when sc_last = '1' and n_now = 0 else '0';

  process (clk)
    variable c, o : cand_t;
    variable dd : signed(13 downto 0);
    variable t, u : w_t;
    variable x, z : w_t;
    variable hh : yaw_t;
    variable yw : integer;
    variable x0b, x1b, z0b, z1b, sw : integer;
    variable r, zf : integer;
    variable ax, lhs, rhs, tzr : signed(39 downto 0);
    variable vis, bok : boolean;
    variable e : lent_t;
    variable issue : boolean;
    variable lsd : d_t;
    variable ent, p1v, p2v : lent_t;
    variable sv : natural range 0 to 2;
    variable i1v, i2v : natural range 0 to 511;
    variable tot : integer;
    variable nn : natural range 0 to 513;
    variable k : natural range 0 to 511;
  begin
    if rising_edge(clk) then
      cl_re <= '0'; ls_re <= '0'; tg_v <= '0'; l_we <= '0'; l_re <= '0';
      for i in 0 to 3 loop mA(i) <= (others => '0'); mB(i) <= (others => '0'); end loop;

      -- ------------------------------------------------------------ prep
      if prep = '1' then
        p_pos <= pos;
        pc <= 1;
        gen_on <= '0';
        cat <= C_DONE;
        nxt <= CAND_ZERO;
        h_fin <= '1'; h_v <= '0';
      elsif pc < 31 then
        pc <= pc + 1;
      end if;
      case pc is
        when 1 =>
          cl_re <= '1'; cl_ra <= resize(shift_right(p_pos, G_CL_LOG2), 10);
          -- category ranges, clamped to [0, CL_REACH)
          t := resize(shift_left(shift_right(signed('0' & p_pos) - 16384, 14), 14), 28);
          rs(C_L0) <= resize(maximum(t, to_signed(0, 28)), 26);
          rs(C_SLP) <= resize(maximum(t, to_signed(0, 28)), 26);
          t := resize(shift_left(shift_right(signed('0' & p_pos) + G_LADDER(0, 2), 16), 16), 28);
          re(C_L0) <= resize(minimum(t, to_signed(G_CL_REACH, 28)), 26);
          rs(C_L1) <= resize(maximum(t, to_signed(0, 28)), 26);
          t := resize(shift_left(shift_right(signed('0' & p_pos) + G_LADDER(1, 2), 16), 16), 28);
          re(C_L1) <= resize(minimum(t, to_signed(G_CL_REACH, 28)), 26);
          t := resize(signed('0' & p_pos) + G_SLEEPER_END, 28);
          re(C_SLP) <= resize(minimum(t, to_signed(G_CL_REACH, 28)), 26);
          rs(C_TWR) <= resize(shift_left(shift_right(signed('0' & p_pos), 15), 15), 26);
          t := resize(signed('0' & p_pos) + G_TOWER_END, 28);
          re(C_TWR) <= resize(minimum(t, to_signed(G_CL_REACH, 28)), 26);
          t := resize(shift_left(shift_right(signed('0' & p_pos) + G_WIRE_START + 2 ** G_TOWER_PITCH_LOG2 - 1,
                                             G_TOWER_PITCH_LOG2), G_TOWER_PITCH_LOG2), 28);
          rs(C_WIRE) <= resize(t, 26);
          t := resize(signed('0' & p_pos) + G_WIRE_END, 28);
          re(C_WIRE) <= resize(minimum(t, to_signed(G_CL_REACH, 28)), 26);
          -- the lineside bucket
          t := resize(signed('0' & p_pos) - G_SCENE_BEHIND, 28);
          if t < 0 then t := (others => '0'); end if;
          k := minimum(to_integer(shift_right(t, G_SECTION_LOG2)), G_LS_INDEX'length - 1);
          lsj <= G_LS_INDEX(k);
          ls_re <= '1'; ls_ra <= to_unsigned(G_LS_INDEX(k), 10);
          ls_v <= '0'; ls_wait <= 4;
        when 2 =>
          cl_re <= '1'; cl_ra <= resize(shift_right(p_pos, G_CL_LOG2), 10) + 1;
          cat <= C_L0; gd <= rs(C_L0); sub <= 0; pf <= 0;
          gen_on <= '1';
        when 5 =>
          c_x0 <= cl_x(cl_rd); c_z0 <= cl_z(cl_rd); c_h0 <= cl_h(cl_rd);
        when 6 =>
          dd := signed('0' & p_pos(G_CL_LOG2 - 1 downto 0));
          mA(0) <= resize(cl_x(cl_rd) - c_x0, 25); mB(0) <= resize(dd, 18);
          mA(1) <= resize(cl_z(cl_rd) - c_z0, 25); mB(1) <= resize(dd, 18);
          mA(2) <= to_signed(hs(cl_h(cl_rd) - c_h0), 25); mB(2) <= resize(dd, 18);
        when 9 =>
          cx <= c_x0 + shr(mP(0), G_CL_LOG2);
          cz <= c_z0 + shr(mP(1), G_CL_LOG2);
          hh := c_h0 + unsigned(resize(shift_right(mP(2), G_CL_LOG2), G_YAW_LOG2));
          ch <= hh;
          tg_v <= '1'; tg_a <= (not hh) + 1;           -- -heading
        when 14 =>
          cc <= tg_c; sc <= tg_s;
        when others =>
          null;
      end case;

      -- ------------------------------------------------------------ lineside reads
      if ls_wait > 0 then
        ls_wait <= ls_wait - 1;
        if ls_wait = 1 then ls_v <= '1'; end if;
      end if;

      -- ------------------------------------------------------------ the phase
      -- issue cycles: start, then every 6 cycles while candidates are left
      issue := false;
      if start = '1' then
        assert pc >= SCENE_PREP report "gpu_scene: start before the camera is ready" severity failure;
        assert nxt.v = '1' report "gpu_scene: no first candidate at start" severity failure;
        sc_on <= '1'; iss_on <= '1'; ending <= '0';
        slot <= 1;
        n <= 0; total <= 0; keep <= (others => '1');
        issue := true;
      elsif sc_on = '1' then
        if slot = 5 then slot <= 0; else slot <= slot + 1; end if;
        if slot = 0 and iss_on = '1' then issue := true; end if;
      end if;
      pp(1) <= CAND_ZERO;
      if issue then
        if nxt.v = '1' then
          -- age 0: entry k's read; the chord's distance
          o := nxt;
          cl_re <= '1'; cl_ra <= resize(shift_right(o.d, G_CL_LOG2), 10);
          if o.chord > 0 then
            t := resize(signed('0' & o.d), 28) + 2 ** (o.chord - 1);
            if t > G_CL_REACH - 1 then t := to_signed(G_CL_REACH - 1, 28); end if;
            o.dm := unsigned(t(23 downto 0));
          else
            o.dm := o.d;
          end if;
          pp(1) <= o;
          nxt.v <= '0';
        else
          assert gen_on = '0' report "gpu_scene: the next candidate is late" severity failure;
          -- none left: the last one (issued 6 cycles ago) is written in 15 cycles
          iss_on <= '0'; ending <= '1'; endc <= 14;
        end if;
      end if;
      if ending = '1' and endc > 0 then endc <= endc - 1; end if;
      -- the drop scan's reads start in the scene's last 4 cycles (the RAM's latency;
      -- scan_rd is set 5 cycles before the end, the first address presented 3 before)
      if ending = '1' and endc = 4 then
        scan_rd <= '1'; sa <= 0;
      end if;

      -- ------------------------------------------------------------ the generator
      c := CAND_ZERO;
      if gen_on = '1' and nxt.v = '0' then
        -- one step: make the next candidate, or move on
        case cat is
          when C_L0 | C_L1 =>
            if sub = 0 then
              if gd < re(cat) then
                c := mk(gd, ground(cat, gd), 0, 0, 0, '0', grass(gd, G_LADDER(cat, 0)), 0);
                sub <= 1;
              else
                cat <= cat + 1;
                if cat = C_L0 then gd <= rs(C_L1); else pf <= 0; sub <= 0; end if;
              end if;
            else
              if cap_at(gd) then
                c := mk(gd, G_MID_GROUND_CAP, 0, 0, 0, '0', "00", 0);
              end if;
              gd <= gd + 2 ** G_LADDER(cat, 0);
              sub <= 0;
            end if;
          when C_STOP =>
            if pf < NPF then
              if sub = 0 then
                lsd := to_signed(G_STOP_LINES(pf) + G_STOP_MARK_Z, 26);
              else
                lsd := to_signed(G_STOP_LINES(pf), 26);       -- R151: the sign at the line
              end if;
              if lsd >= 0 and lsd < G_CL_REACH then
                if sub = 0 then
                  c := mk(lsd, G_MID_STOPBAR, 0, 0, 0, '0', "00", 0);
                else
                  c := mk(lsd, G_MID_STOPMARKER, 0, 0, 0, '0', "00", 0);
                end if;
              end if;
              if sub = 0 then sub <= 1; else sub <= 0; pf <= pf + 1; end if;
            else
              cat <= C_SLP; gd <= rs(C_SLP); sub <= 0;
            end if;
          when C_SLP | C_TWR =>
            if gd < re(cat) then
              if cat = C_SLP then
                c := mk(gd, G_MID_SLEEPERS, 0, 0, 0, '0', "00", G_SLEEPER_GROUP_LOG2);
                gd <= gd + 2 ** G_SLEEPER_GROUP_LOG2;
              else
                if gd - signed('0' & p_pos) < G_TOWER_NEAR then k := 0;
                elsif gd - signed('0' & p_pos) < G_TOWER_DIST then k := 1;
                else k := 2; end if;
                c := mk(gd, G_MID_TOWER(k, to_integer(unsigned(gd(G_TOWER_PITCH_LOG2 downto G_TOWER_PITCH_LOG2)))),
                        G_TOWER_X, 0, 0, '0', "00", 0);
                gd <= gd + 2 ** G_TOWER_PITCH_LOG2;
              end if;
            else
              cat <= cat + 1;
              gd <= rs(cat + 1); sub <= 0;
            end if;
          when C_WIRE =>
            if gd < re(C_WIRE) then
              k := to_integer(unsigned(gd(G_WIRE_PIECE_LOG2 + 1 downto G_WIRE_PIECE_LOG2)));
              c := mk(gd, G_MID_WIRE(to_integer(unsigned(gd(G_TOWER_PITCH_LOG2 downto G_TOWER_PITCH_LOG2))), k + 4 * sub),
                      0, 0, 0, '0', "00", G_WIRE_PIECE_LOG2);
              if sub = 0 then sub <= 1; else sub <= 0; gd <= gd + 2 ** G_WIRE_PIECE_LOG2; end if;
            else
              cat <= C_LS; sub <= 0;
            end if;
          when C_LS =>
            if lsj >= G_N_LINESIDE then
              cat <= C_DONE; gen_on <= '0';
            elsif ls_v = '1' then
              lsd := resize(signed('0' & ls_rd(71 downto 49)), 26);
              if lsd >= signed('0' & p_pos) + G_SCENE_Z_FAR then
                cat <= C_DONE; gen_on <= '0';
              else
                assert lsd < G_CL_REACH report "gpu_scene: a lineside entry past the centreline" severity failure;
                k := to_integer(unsigned(ls_rd(18 downto 13)));
                if G_MREC_CHORD(k) /= 0 then sw := G_PF_LEN_LOG2; else sw := 0; end if;
                c := mk(lsd, k, to_integer(signed(ls_rd(48 downto 32))), to_integer(signed(ls_rd(31 downto 19))),
                        to_integer(unsigned(ls_rd(12 downto 1))), ls_rd(0), "00", sw);
                -- the next entry
                lsj <= lsj + 1;
                ls_v <= '0';
                if lsj + 1 < G_N_LINESIDE then
                  ls_re <= '1'; ls_ra <= to_unsigned(lsj + 1, 10); ls_wait <= 4;
                end if;
              end if;
            end if;
          when others =>
            gen_on <= '0';
        end case;
        if c.v = '1' then nxt <= c; end if;
      end if;

      -- ------------------------------------------------------------ the pipeline
      for a in 2 to AGES - 1 loop
        pp(a) <= pp(a - 1);
      end loop;
      -- age 1, 2, 3: the centreline reads
      if pp(1).v = '1' then cl_re <= '1'; cl_ra <= resize(shift_right(pp(1).d, G_CL_LOG2), 10) + 1; end if;
      if pp(2).v = '1' then cl_re <= '1'; cl_ra <= resize(shift_right(pp(2).dm, G_CL_LOG2), 10); end if;
      if pp(3).v = '1' then cl_re <= '1'; cl_ra <= resize(shift_right(pp(3).dm, G_CL_LOG2), 10) + 1; end if;
      -- age 4: entry k
      if pp(4).v = '1' then
        o := pp(4);
        o.x0 := cl_x(cl_rd); o.z0 := cl_z(cl_rd); o.h0 := cl_h(cl_rd);
        pp(5) <= o;
      end if;
      -- age 5: entry k + 1; the pose's three products
      if pp(5).v = '1' then
        o := pp(5);
        dd := signed('0' & o.d(G_CL_LOG2 - 1 downto 0));
        mA(0) <= resize(cl_x(cl_rd) - o.x0, 25); mB(0) <= resize(dd, 18);
        mA(1) <= resize(cl_z(cl_rd) - o.z0, 25); mB(1) <= resize(dd, 18);
        mA(2) <= to_signed(hs(cl_h(cl_rd) - o.h0), 25); mB(2) <= resize(dd, 18);
      end if;
      -- age 6: the chord's entry km
      if pp(6).v = '1' then
        o := pp(6);
        o.hm0 := cl_h(cl_rd);
        pp(7) <= o;
      end if;
      -- age 7: km + 1, the chord heading's product
      if pp(7).v = '1' then
        o := pp(7);
        dd := signed('0' & o.dm(G_CL_LOG2 - 1 downto 0));
        mA(3) <= to_signed(hs(cl_h(cl_rd) - o.hm0), 25); mB(3) <= resize(dd, 18);
      end if;
      -- age 8: the pose
      if pp(8).v = '1' then
        o := pp(8);
        x := o.x0 + shr(mP(0), G_CL_LOG2);
        z := o.z0 + shr(mP(1), G_CL_LOG2);
        hh := o.h0 + unsigned(resize(shift_right(mP(2), G_CL_LOG2), G_YAW_LOG2));
        assert x >= -2 ** (G_WORLD_BITS - 1) and x < 2 ** (G_WORLD_BITS - 1)
          report "gpu_scene: x outside the world format" severity error;
        o.xc := x - cx; o.zc := z - cz; o.h := hh;
        tg_v <= '1'; tg_a <= hh;
        pp(9) <= o;
      end if;
      -- age 10: the chord heading, the yaw, the yaw relative to the camera
      if pp(10).v = '1' then
        o := pp(10);
        hh := o.hm0 + unsigned(resize(shift_right(mP(3), G_CL_LOG2), G_YAW_LOG2));
        hh := hh - o.h;
        if o.chord = 0 then hh := (others => '0'); end if;
        o.rel := o.h + o.yaw + hh - ch;                -- 12-bit adds wrap at YAW_STEPS, as the
                                                       -- twin's & (YAW_STEPS - 1) and heading_signed
        tg_v <= '1'; tg_a <= o.rel;
        pp(11) <= o;
      end if;
      -- age 13: the offset across the track
      if pp(13).v = '1' then
        o := pp(13);
        mA(0) <= resize(o.dx, 25); mB(0) <= resize(tg_c, 18);
        mA(1) <= resize(o.dx, 25); mB(1) <= resize(tg_s, 18);
      end if;
      -- age 15: the box's nearest and farthest corners
      if pp(15).v = '1' then
        o := pp(15);
        x0b := G_MREC_BOX_X0(o.m); x1b := G_MREC_BOX_X1(o.m);
        z0b := G_MREC_BOX_Z0(o.m); z1b := G_MREC_BOX_Z1(o.m);
        if o.mir = '1' then sw := x0b; x0b := -x1b; x1b := -sw; end if;
        if tg_c >= 0 then
          mA(0) <= to_signed(z0b, 25); mA(2) <= to_signed(z1b, 25);
        else
          mA(0) <= to_signed(z1b, 25); mA(2) <= to_signed(z0b, 25);
        end if;
        if tg_s >= 0 then
          mA(1) <= to_signed(x1b, 25); mA(3) <= to_signed(x0b, 25);
        else
          mA(1) <= to_signed(x0b, 25); mA(3) <= to_signed(x1b, 25);
        end if;
        mB(0) <= resize(tg_c, 18); mB(1) <= resize(tg_s, 18);
        mB(2) <= resize(tg_c, 18); mB(3) <= resize(tg_s, 18);
      end if;
      -- age 16: the world offset to the camera, rotated by -heading
      if pp(16).v = '1' then
        o := pp(16);
        t := o.xc + shr(mP(0), G_TRIG_FRAC);
        u := o.zc - shr(mP(1), G_TRIG_FRAC);
        assert t >= -2 ** (G_WORLD_BITS - 1) and t < 2 ** (G_WORLD_BITS - 1) and
               u >= -2 ** (G_WORLD_BITS - 1) and u < 2 ** (G_WORLD_BITS - 1)
          report "gpu_scene: inst.dx or inst.dz outside the world format" severity error;
        mA(0) <= resize(t, 25); mB(0) <= resize(cc, 18);
        mA(1) <= resize(u, 25); mB(1) <= resize(sc, 18);
        mA(2) <= resize(u, 25); mB(2) <= resize(cc, 18);
        mA(3) <= resize(t, 25); mB(3) <= resize(sc, 18);
      end if;
      -- age 18: the box bounds
      if pp(18).v = '1' then
        o := pp(18);
        o.near := shr(resize(mP(0), 44) - resize(mP(1), 44), G_TRIG_FRAC);
        o.far := shr(resize(mP(2), 44) - resize(mP(3), 44), G_TRIG_FRAC);
        pp(19) <= o;
      end if;
      -- age 19: camera space
      if pp(19).v = '1' then
        o := pp(19);
        o.tx := shr(resize(mP(0), 44) + resize(mP(1), 44), G_TRIG_FRAC);
        o.tz := shr(resize(mP(2), 44) - resize(mP(3), 44), G_TRIG_FRAC);
        pp(20) <= o;
      end if;
      -- age 20: visible, the box in front, the triangle bound
      if pp(20).v = '1' then
        o := pp(20);
        r := G_MREC_RADIUS(o.m);
        zf := minimum(G_MREC_ZFAR(o.m), G_SCENE_Z_FAR);
        tzr := resize(o.tz, 40);
        vis := not (tzr + r < G_Z_NEAR or tzr - r > zf);
        ax := abs(resize(o.tx, 40));
        lhs := shift_left(ax - r, G_FOCAL_LOG2);
        rhs := shift_left(tzr + r, 7) + shift_left(tzr + r, 6) + shift_left(tzr + r, 3);
        assert G_CXB = 200 report "gpu_scene: the CXB shift-adds are for 200" severity failure;
        vis := vis and lhs <= rhs and not G_EMPTY;
        bok := resize(o.tz, 40) + resize(o.far, 40) >= G_Z_NEAR;
        if vis and bok then o.emit := '1'; else o.emit := '0'; end if;
        if resize(o.tz, 40) + resize(o.near, 40) < G_Z_NEAR then
          o.bound := 2 * G_MREC_NT(o.m);
        else
          o.bound := G_MREC_NT(o.m);
        end if;
        pp(21) <= o;
      end if;

      -- ------------------------------------------------------------ age 21: the list
      tot := total;
      nn := n_now;
      if pp(21).v = '1' and pp(21).emit = '1' then
        o := pp(21);
        e.inst.model := to_unsigned(o.m, 6);
        assert o.tx >= -2 ** (G_LIST_X_BITS - 1) and o.tx < 2 ** (G_LIST_X_BITS - 1) and
               o.tz >= -2 ** (G_LIST_Z_BITS - 1) and o.tz < 2 ** (G_LIST_Z_BITS - 1)
          report "gpu_scene: an entry outside the list formats" severity error;
        e.inst.tx := resize(o.tx, G_LIST_X_BITS);
        e.inst.ty := resize(o.dy, G_CAM_Y_BITS) - G_EYE_H;
        e.inst.tz := resize(o.tz, G_LIST_Z_BITS);
        e.inst.rel := o.rel;
        e.inst.mirror := o.mir;
        e.inst.tone := o.tone;
        if G_MREC_PROT(o.m) /= 0 then e.prot := '1'; else e.prot := '0'; end if;
        e.bound := o.bound;
        assert n < G_LIST_ENTRIES report "gpu_scene: the instance list is full" severity failure;
        l_we <= '1'; l_wa <= to_unsigned(n, 9); l_wd <= pack(e);
        if n = 0 then h_r <= e; end if;
        tot := total + o.bound;
        n <= nn;
        total <= tot;
      end if;

      -- the scene's last cycle: a drop phase follows if the bound is over the limit
      if sc_last = '1' then
        sc_on <= '0'; ending <= '0';
        cur <= 0;
        if tot_now > G_LIMIT then
          dr_on <= '1';
          sk <= 0;
          assert nn >= 5 report "gpu_scene: a drop with fewer than 5 entries" severity failure;
        else
          scan_rd <= '0';
          if nn > 0 then h_v <= '1'; h_fin <= '0'; else h_v <= '0'; h_fin <= '1'; end if;
        end if;
      end if;

      -- ------------------------------------------------------------ the drop scan
      -- reads: entry sa each cycle, wrapping at n (final before the first wrap)
      if scan_rd = '1' then
        l_re <= '1'; l_ra <= to_unsigned(sa, 9);
        if sa + 1 >= nn and sc_on = '0' then sa <= 0; else sa <= sa + 1; end if;
      end if;
      if dr_on = '1' then
        -- compare (sbest, sbz, sbb: the concurrent process), and the pass's first two
        -- kept entries, one of which is the head when the drops end
        ent := unpack(l_rd);
        k := sk;
        best <= sbest; bz <= sbz; bb <= sbb;
        if k = 0 then sv := 0; else sv := seen; end if;
        i1v := i1; i2v := i2; p1v := pf1; p2v := pf2;
        if keep(k) = '1' then
          if sv = 0 then
            p1v := ent; i1v := k; sv := 1;
          elsif sv = 1 then
            p2v := ent; i2v := k; sv := 2;
          end if;
        end if;
        seen <= sv; i1 <= i1v; i2 <= i2v; pf1 <= p1v; pf2 <= p2v;
        if k = n - 1 then
          assert sbest >= 0 report "gpu_scene: the protected instances alone exceed the limit"
            severity failure;
          keep(sbest) <= '0';
          total <= total - sbb;
          if dr_last = '1' then
            dr_on <= '0';
            scan_rd <= '0';
            if sbest /= i1v then
              h_r <= p1v; cur <= i1v; h_v <= '1'; h_fin <= '0';
            elsif sv = 2 then
              h_r <= p2v; cur <= i2v; h_v <= '1'; h_fin <= '0';
            else
              h_v <= '0'; h_fin <= '1';
            end if;
          end if;
          sk <= 0;
        else
          sk <= k + 1;
        end if;
      end if;

      -- ------------------------------------------------------------ the head
      if adv = '1' then
        assert h_v = '1' report "gpu_scene: adv with no entry at head" severity failure;
        h_v <= '0';
        srch <= '1'; sidx <= cur + 1;
      end if;
      if srch = '1' then
        if sidx >= n then
          srch <= '0'; h_fin <= '1';
        elsif keep(sidx) = '1' then
          srch <= '0';
          l_re <= '1'; l_ra <= to_unsigned(sidx, 9);
          cur <= sidx;
          fwait <= 4;
        elsif sdel < G_HEAD_SLOW then
          sdel <= sdel + 1;
        else
          sdel <= 0;
          sidx <= sidx + 1;
        end if;
      end if;
      if fwait > 0 then
        fwait <= fwait - 1;
        if fwait = 1 then
          h_r <= unpack(l_rd); h_v <= '1';
        end if;
      end if;
      -- reset (ruling R71: one reset for every block): back to idle, nothing of the
      -- old job runs on
      if rst = '1' then
        pc <= 31; gen_on <= '0'; ls_wait <= 0;
        sc_on <= '0'; iss_on <= '0'; ending <= '0'; dr_on <= '0'; scan_rd <= '0';
        srch <= '0'; sdel <= 0; fwait <= 0;
        h_v <= '0'; h_fin <= '1';
        l_we <= '0'; l_re <= '0';
        pp <= (others => CAND_ZERO);
      end if;
    end if;
  end process;
end architecture;
