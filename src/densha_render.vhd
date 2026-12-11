-- densha_render: view in, 12-bit colour out (architecture §6, §7, §8; rulings
-- R17..R33, R37, R39).
--
-- Drafted with generative AI (Claude Opus, Stage 1 coder session); no course
-- starting point. A port of the flat Stage 0 picture, tools/densha/render.py at
-- tag densha99-stage0, bit for bit.
--
-- Control (ruling R33, review s1-m6): the view is latched on every setup pulse.
-- Frame setup starts only inside the start window: vertical blanking with at
-- least FRAME_SETUP_BUDGET cycles left before the line_tick of row V_TOTAL-1
-- (row*H_TOTAL + col <= (V_TOTAL-1)*H_TOTAL + H_ACTIVE - FRAME_SETUP_BUDGET:
-- row 611, col 800 at 800x600). A pulse outside the window is held and acted on
-- at row V_ACTIVE of the next blanking. A pulse while frame setup is busy
-- restarts it from the newer view; reset requests a frame setup of VIEW_ZERO.
-- Every register width is derived from the generated constants it holds, and
-- elaboration-time checks (CHK) stop on a constant that outgrows one. fs_cycles counts the cycles from the accepted setup to the
-- last frame-register write. Line setup starts on line_tick when the next row is
-- visible and writes the NEXT bank of line registers; one commit at
-- col = H_TOTAL-1 copies it to the CURRENT bank, which the pixel path reads.
--
-- Layers (R37: the sky and HUD layers outlive this renderer). Each has its own
-- line-setup sequencer and its own pixel logic; they meet only in these signals:
--   sky    : sky band colour and the hill silhouette          -> sky_col
--   scene  : track, platform, gantries, whistle sign          -> scene_col, scene_on
--   hud    : shutter / terminal / visor / shelf chrome         -> chrome_col, chrome_on
--            stop sight and text (shadow, ink)                 -> hud_col, hud_on
--   compose (S3): chrome, else scene over sky; hud on top; flash; active gate.
--
-- Pixel path (RENDER_LATENCY = 3 here; more stages are pure delay):
--   S1  |col - CX|, side, hill ROM, line-buffer read (50:1), chevron stripe bit
--   S2  column comparators and layer masks, glyph ROM rows, HUD palette
--   S3  layer colour muxes, composition, flash, active gate -> rgb
-- The 3D build (Stage 1b M5, rulings R37, R59 J4; edited with generative AI, Claude
-- Opus, Stage 1b coder session): gpu_video instantiates this renderer with G_3D true.
-- Then the banner line and the flat stop sight are not drawn, the text line G_SKIP_LINE
-- (the 4x numeral line) is never matched, the scene band shows ext_scene (the 3D
-- view with its sky and sight), and ext_face (the HUD face) goes over the text where
-- the shutter is open and the band is not the calibration terminal; flash after it.
-- G_HUD2 (Stage 5c, with G_3D; densha_render's part of hud2.compose): S3 outputs only
-- the base under gpu_hud: the strip's sky and the open view (ext_scene), the doors
-- black and their gold leading edge, black elsewhere; no text, face or flash.
-- The defaults (G_3D false, ext_* unused) leave the flat picture unchanged bit for bit.
-- vw_cur is the view the current frame was set up from.
-- Inference intent (for the Stage 5 utilisation check): every ROM is an array
-- constant read through a register; ZLUT, HILL, FONT, FONT_OUT, the text program
-- and the line table are small and should map to LUTs (distributed ROM). The two
-- multipliers (frame setup, line setup) are `*` between registers with a
-- registered product: one DSP48E1 each.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;

entity densha_render is
  generic (
    G_3D        : boolean := false;
    G_SKIP_LINE : integer := -1;
    G_HUD2      : boolean := false            -- Stage 5c: the base under gpu_hud (see S3)
  );
  port (
    clk       : in  std_logic;
    rst       : in  std_logic;
    col       : in  unsigned(10 downto 0);
    row       : in  unsigned(9 downto 0);
    active    : in  std_logic;
    hsync_in  : in  std_logic;
    vsync_in  : in  std_logic;
    line_tick : in  std_logic;
    setup     : in  std_logic;
    vw        : in  view_t;
    rgb       : out unsigned(11 downto 0);
    hsync     : out std_logic;
    vsync     : out std_logic;
    ext_scene   : in  unsigned(11 downto 0) := (others => '0');
    ext_face    : in  unsigned(11 downto 0) := (others => '0');
    ext_face_on : in  std_logic := '0';
    vw_cur      : out view_t
  );
end entity;

architecture rtl of densha_render is

  constant L        : natural := RENDER_LATENCY;
  constant CELLS    : natural := LINEBUF_CELLS;                       -- 50
  constant CMAX     : natural := 2 ** COL_BITS - 1;                   -- saturated column, 2047
  constant OBJ_SH   : natural := CAM_LOG2_CAM_H + RQ_FRAC;            -- object shift, 14
  constant LAT_SH   : natural := CAM_LOG2_CAM_H;                      -- ground lateral shift, 10
  constant PF_SH    : natural := CAM_LOG2_CAM_H - PLATFORM_PLANE_SHIFT;  -- platform plane, 9
  constant CAM_H    : integer := 2 ** CAM_LOG2_CAM_H;
  constant FOCAL_SH : natural := CAM_LOG2_FH - CAM_LOG2_CAM_H;        -- log2 FOCAL, 10
  constant NSLOT    : natural := GANTRY_SLOTS;                        -- 6
  constant REM0     : natural := 2 ** (CAM_LOG2_FH + RQ_FRAC - RQ_BITS);  -- divider start
  constant GCB      : natural := GLYPH_CODE_BITS;

  -- width helpers: every register width below is derived from the generated
  -- constants it must hold, so a changed constant changes the width or fails
  -- an elaboration assert, never a silent truncation
  function ubits(x : natural) return positive is       -- bits for 0 .. x
    variable n : positive := 1;
  begin
    while n < 31 and 2 ** n <= x loop
      n := n + 1;
    end loop;
    return n;
  end function;

  function sbits(x : natural) return positive is       -- signed bits for -x .. x
  begin
    return ubits(x) + 1;
  end function;

  function amax(a : int_array) return integer is
    variable m : integer := a(a'low);
  begin
    for i in a'range loop
      if a(i) > m then m := a(i); end if;
    end loop;
    return m;
  end function;

  function amin(a : int_array) return integer is
    variable m : integer := a(a'low);
  begin
    for i in a'range loop
      if a(i) < m then m := a(i); end if;
    end loop;
    return m;
  end function;

  function imax(a, b : integer) return integer is
  begin
    if a > b then return a; end if;
    return b;
  end function;

  function iabs(a : integer) return natural is
  begin
    if a < 0 then return -a; end if;
    return a;
  end function;

  subtype col_t   is unsigned(COL_BITS - 1 downto 0);       -- 0..2047, saturating
  subtype rowx_t  is signed(ROW_BITS - 1 downto 0);         -- object extents, may be < 0
  subtype depth_t is signed(DEPTH_BITS - 1 downto 0);       -- +-16.7 km from the camera
  subtype c12_t   is unsigned(rgb'range);                  -- one 12-bit colour
  subtype code_t  is unsigned(GCB - 1 downto 0);

  constant ROWU_W : positive := row'length;                          -- screen rows, 10
  constant POS_W  : positive := VIEW_ZERO.pos_mm'length;              -- 24
  constant WIPE_W : positive := VIEW_ZERO.wipe'length;                -- 10
  constant HALF_W : positive := WIPE_W - 1;                           -- wipe / 2
  -- shutter rows: WIPE_CENTRE +- (wipe / 2 + WIPE_EDGE_ROWS), compared with 0..V_ACTIVE-1
  constant SH_W   : positive := sbits(imax(WIPE_CENTRE + 2 ** HALF_W + WIPE_EDGE_ROWS, V_ACTIVE));
  constant DY_W   : positive := sbits(SHAKE_DY);                      -- f_dy: -SHAKE_DY .. SHAKE_DY
  constant HUP_W  : positive := ubits(HORIZON_Y - VIEW_TOP);          -- sky rows above the horizon
  constant R_W    : positive := ubits(VIEW_BOT - HORIZON_Y);          -- ground rows below it
  constant YS_W   : positive := sbits(2 ** ROWU_W - 1 + SHAKE_DY);    -- a row moved by the shake
  -- an object's foot row: HORIZON_Y + (r_q >> RQ_FRAC)
  constant FOOT_W : positive := ubits(HORIZON_Y + 2 ** (RQ_BITS - RQ_FRAC) - 1);
  -- the gantry walk: first depth <= z_min - 1 + pitch, then NSLOT more pitches
  constant GZ_W   : positive := ubits(CAM_Z_MIN - 1 + (NSLOT + 1) * 2 ** GANTRY_PITCH_LOG2);
  -- line-setup laterals: half widths x r, and the chevron seed -CX x zt
  constant LM_K   : int_array(0 to 6) := (
    RAIL_HALF_GAUGE - RAIL_HEAD_HALF, RAIL_HALF_GAUGE + RAIL_HEAD_HALF, TIE_HALF_LEN,
    BALLAST_HALF, PLATFORM_EDGE, PLATFORM_EDGE + PLATFORM_YELLOW, PLATFORM_BACK);
  constant LM_A_W : positive := sbits(imax(2 ** R_W - 1, 2 ** (ZLUT_BITS - 1) - 1));
  constant LM_B_W : positive := sbits(imax(amax(LM_K), CX));
  constant LM_P_W : positive := LM_A_W + LM_B_W;
  constant HILL_W : positive := HILL_BITS;
  constant ATT_W  : positive := TXT_ATTR_BITS;
  constant VF_W   : positive := VIEW_FIELD_BITS;
  constant FL_W   : positive := TXT_SHADOW_BIT + 1;                   -- FIELD entry flags word
  constant BCD_W  : positive := 4;                                    -- one BCD digit (definition)
  function fit_count(total, w : positive) return natural is          -- floor(total / w)
    variable n, t : natural := 0;
  begin
    while t + w <= total loop
      t := t + w;
      n := n + 1;
    end loop;
    return n;
  end function;
  constant BCD_N  : positive := fit_count(VF_W, BCD_W);               -- digits in a view field, 6
  -- frame-setup multiplicands: r_q x one of these per object edge or height.
  -- Index: 0 platform edge; 1..6 sign; 7..11 gantry (see ob_const)
  constant OB_MULT : int_array(0 to 11) := (
    PLATFORM_EDGE,
    SIGN_LAT + SIGN_POST_HALF_W, 2 * SIGN_POST_HALF_W, SIGN_LAT + SIGN_BOARD_HALF_W,
    2 * SIGN_BOARD_HALF_W, CAM_H - SIGN_BOARD_TOP, CAM_H - SIGN_BOARD_BOT,
    GANTRY_LAT + GANTRY_HALF_W, 2 * GANTRY_HALF_W, CAM_H - GANTRY_H, CAM_H - BEAM_TOP,
    CAM_H - BEAM_BOT);
  constant FM_A_W : positive := sbits(imax(iabs(amax(OB_MULT)), iabs(amin(OB_MULT))));
  constant FM_B_W : positive := RQ_BITS + 1;                          -- r_q as a signed operand
  constant FM_P_W : positive := FM_A_W + FM_B_W;

  -- worst-case frame setup, state by state (see frame_setup): accept, platform
  -- walk, its clip, two edge divides with one multiply each, sign walk, the sign
  -- (6 multiplies), gantry init, NSLOT gantries (5 multiplies), the final slot
  -- check, MISC, FIN. Each multiply is 3 cycles; each divide RQ_BITS.
  constant FS_WORST : positive :=
    1 + ROUTE_END'length + 1 + 2 * (RQ_BITS + 3 * 1 + 1) + WHISTLE'length
    + (RQ_BITS + 3 * 6 + 1) + 1 + NSLOT * (1 + RQ_BITS + 3 * 5 + 1) + 1 + 1 + 1;

  -- The last frame position (row, col) at which a setup may start: frame setup
  -- must be idle by the line_tick of row V_TOTAL-1 (col H_ACTIVE), when line
  -- setup for row 0 begins, and is allowed FRAME_SETUP_BUDGET cycles (§2, §6).
  -- So a setup starts only at row*H_TOTAL + col <= (V_TOTAL-1)*H_TOTAL + H_ACTIVE
  -- - FRAME_SETUP_BUDGET. Computed by subtraction: no divider, not even here.
  type pos2_t is array (0 to 1) of natural;
  function last_accept return pos2_t is
    variable cyc : integer := (V_TOTAL - 1) * H_TOTAL + H_ACTIVE - FRAME_SETUP_BUDGET;
    variable r   : natural := 0;
  begin
    while cyc >= H_TOTAL loop
      cyc := cyc - H_TOTAL;
      r := r + 1;
    end loop;
    return (r, cyc);
  end function;
  constant LAST_ACC  : pos2_t := last_accept;
  constant ACC_ROW   : natural := LAST_ACC(0);      -- 611 at 800x600
  constant ACC_COL   : natural := LAST_ACC(1);      -- 800

  -- elaboration-time checks: a constant that outgrows a width stops nvc and
  -- Vivado here, not with a run-time truncation warning
  function check(c : boolean; msg : string) return boolean is
  begin
    assert c report "densha_render: " & msg severity failure;
    return c;
  end function;
  constant CHK : boolean :=
    check(ACC_ROW >= V_ACTIVE, "FRAME_SETUP_BUDGET leaves no vblank to start a frame setup") and
    check(FS_WORST <= FRAME_SETUP_BUDGET, "frame setup worst case exceeds FRAME_SETUP_BUDGET") and
    check(ZLUT'high >= VIEW_BOT - HORIZON_Y, "ZLUT shorter than the ground rows") and
    check(FOOT_W < ROW_BITS, "object foot rows do not fit ROW_BITS") and
    check(GZ_W <= DEPTH_BITS, "gantry depth walk does not fit DEPTH_BITS") and
    check(CAM_Z_FAR < 2 ** Z_BITS, "CAM_Z_FAR does not fit Z_BITS") and
    check(amax(HILL) < 2 ** HILL_W, "HILL does not fit HILL_BITS") and
    check(amax(ROUTE_END) < 2 ** POS_W and amax(ROUTE_START) < 2 ** POS_W
          and amax(ROUTE_STOP_LINE) < 2 ** POS_W and amax(WHISTLE) < 2 ** POS_W,
          "a route position does not fit pos_mm") and
    check(amax(TXT_B) < 2 ** VF_W and amax(TXT_D) < 2 ** VF_W, "text program B/D wider than a field") and
    check(amax(TXT_F) < 2 ** FL_W, "text program flags wider than TXT_SHADOW_BIT") and
    check(HUD_PALETTE'length = 2 ** ATT_W, "HUD_PALETTE is not 2^TXT_ATTR_BITS entries") and
    check(TXT_ATTR_BITS * TXT_SEL_MAX <= VF_W and GCB * TXT_SEL_MAX <= VF_W, "packed selectors too wide") and
    check(STOP_SIGHT_Z < 2 ** (DEPTH_BITS - 1), "STOP_SIGHT_Z does not fit DEPTH_BITS");

  function bool_sl(b : boolean) return std_logic is
  begin
    if b then return '1'; end if;
    return '0';
  end function;

  function sync_off return std_logic is
  begin
    if SYNC_ACTIVE = 1 then return '0'; end if;
    return '1';
  end function;
  constant SYNC_OFF_LVL : std_logic := sync_off;

  function c12(x : integer) return c12_t is
  begin
    return to_unsigned(x, c12_t'length);
  end function;

  function code(x : integer) return code_t is
  begin
    return to_unsigned(x, GCB);
  end function;

  -- a non-negative value as a column offset: anything past the screen saturates
  function sat_col(v : signed) return col_t is
  begin
    if v < 0 then                                  -- not reached: every product here is >= 0
      return (others => '0');
    elsif v > CMAX then
      return to_unsigned(CMAX, COL_BITS);
    end if;
    return resize(unsigned(v), COL_BITS);
  end function;

  -- ------------------------------------------------------------------ setup
  signal view_pend : view_t := VIEW_ZERO;          -- latched on every setup pulse
  signal view_cur  : view_t := VIEW_ZERO;          -- the view this frame is drawn from
  signal setup_req : std_logic := '1';             -- a setup waiting for vblank

  -- ------------------------------------------------------------ frame setup
  type fs_state_t is (FS_IDLE, FS_PF_WALK, FS_PF_Z, FS_SIGN_WALK, FS_G_INIT, FS_G_SLOT,
                      FS_OB_DIV, FS_OB_MUL, FS_OB_FIN, FS_MISC, FS_FIN);
  type fs_job_t is (J_XA, J_XB, J_SIGN, J_GANTRY);
  signal fs_state  : fs_state_t := FS_IDLE;
  signal fs_busy   : std_logic := '0';
  signal fs_done   : std_logic := '0';
  signal fs_cycles : unsigned(15 downto 0) := (others => '0');    -- saturates at 65535
  signal fs_i      : natural range 0 to 7 := 0;                   -- route / whistle / slot index
  signal fs_gz     : unsigned(GZ_W - 1 downto 0) := (others => '0');  -- gantry depth walk

  -- the object engine: one bit-serial divide, then up to 6 multiplies by r_q
  signal ob_job : fs_job_t := J_XA;
  signal ob_z   : unsigned(Z_BITS - 1 downto 0) := (others => '0');
  signal ob_rem : unsigned(DIV_REM_BITS - 1 downto 0) := (others => '0');
  signal ob_q   : unsigned(RQ_BITS - 1 downto 0) := (others => '0');    -- r_q
  signal ob_it  : natural range 0 to RQ_BITS := 0;
  signal ob_k   : natural range 0 to 7 := 0;                      -- multiply index
  signal ob_ph  : natural range 0 to 3 := 0;                      -- multiply phase
  type raw_t is array (0 to 5) of signed(FM_P_W - 1 downto 0);
  signal ob_raw : raw_t := (others => (others => '0'));
  -- frame-setup multiplier (DSP48E1): constant x r_q, operands and product registered
  signal fm_a : signed(FM_A_W - 1 downto 0) := (others => '0');
  signal fm_b : signed(FM_B_W - 1 downto 0) := (others => '0');
  signal fm_p : signed(FM_P_W - 1 downto 0) := (others => '0');

  -- frame registers ------------------------------------------------------
  type gslot_t is record
    valid     : std_logic;
    inner     : col_t;
    outer     : col_t;
    foot      : unsigned(FOOT_W - 1 downto 0);
    foot_r    : unsigned(FOOT_W - 1 downto 0);
    top       : rowx_t;
    btop      : rowx_t;
    bbot      : rowx_t;
    behind_pf : std_logic;
  end record;
  constant GSLOT_NONE : gslot_t := ('0', (others => '0'), (others => '0'), (others => '0'),
                                    (others => '0'), (others => '0'), (others => '0'),
                                    (others => '0'), '0');
  type gslots_t is array (0 to NSLOT - 1) of gslot_t;
  type sign_t is record
    valid : std_logic;
    inner, outer, b_in, b_out : col_t;
    foot  : unsigned(FOOT_W - 1 downto 0);
    btop, bbot : rowx_t;
  end record;
  constant SIGN_NONE : sign_t := ('0', (others => '0'), (others => '0'), (others => '0'),
                                  (others => '0'), (others => '0'), (others => '0'),
                                  (others => '0'));
  signal f_g       : gslots_t := (others => GSLOT_NONE);
  signal f_sign    : sign_t := SIGN_NONE;
  signal f_pf      : std_logic := '0';                 -- a platform is drawn
  signal f_pf_stp  : std_logic := '0';                 -- it is a stopping platform
  signal f_z_a, f_z_b, f_z_s : depth_t := (others => '0');
  signal f_wall    : std_logic := '0';
  signal f_xa, f_xb : col_t := (others => '0');
  signal f_aim_on  : std_logic := '0';
  signal f_aim     : depth_t := (others => '0');
  signal f_dy      : signed(DY_W - 1 downto 0) := (others => '0');  -- -SHAKE_DY, 0, +SHAKE_DY
  signal f_flash   : std_logic := '0';
  signal f_lo, f_hi : signed(SH_W - 1 downto 0) := (others => '0'); -- shutter opening rows
  signal f_shutter : std_logic := '0';
  signal f_sight   : std_logic := '0';
  signal f_calib   : std_logic := '1';
  signal f_banner  : integer range -1 to 63 := -1;     -- text line of the banner
  signal f_blink   : std_logic := '0';
  signal f_thr_ok, f_brk_ok, f_all_ok : std_logic := '0';

  -- ------------------------------------------------------------- line setup
  signal ls_start  : std_logic;                        -- this cycle: prepare row ls_ny
  signal ls_ny     : unsigned(ROWU_W - 1 downto 0);
  signal ls_busy   : std_logic := '0';
  signal ls_done   : std_logic := '0';
  signal ls_ready  : std_logic := '0';
  signal ls_cycles : unsigned(8 downto 0) := (others => '0');    -- saturates at 511
  signal sc_fin, hd_fin : std_logic := '1';            -- each layer's sequencer is finished

  -- scene line setup
  signal sc_t   : natural range 0 to 15 := 0;
  signal sc_run : std_logic := '0';
  signal sc_ys  : unsigned(ROWU_W - 1 downto 0) := (others => '0');
  signal sc_r   : unsigned(R_W - 1 downto 0) := (others => '0');  -- ys - HORIZON_Y, ground rows
  signal sc_gnd : std_logic := '0';                    -- ys > HORIZON_Y
  signal sc_z   : unsigned(ZLUT_BITS - 1 downto 0) := (others => '0');
  signal sc_zt  : unsigned(ZLUT_BITS - 2 downto 0) := (others => '0');
  signal sc_dz  : unsigned(DEPTH_BITS - 1 downto 0) := (others => '0');
  type lraw_t is array (0 to 6) of signed(LM_P_W - 1 downto 0);
  signal sc_raw : lraw_t := (others => (others => '0'));
  -- line-setup multiplier (DSP48E1): operands and product registered
  signal lm_a : signed(LM_A_W - 1 downto 0) := (others => '0');
  signal lm_b : signed(LM_B_W - 1 downto 0) := (others => '0');
  signal lm_p : signed(LM_P_W - 1 downto 0) := (others => '0');

  -- hud line setup
  -- each text-program column gets the range its generated ROM actually holds
  subtype txt_kind_t is integer range amin(TXT_KIND) to amax(TXT_KIND);
  subtype txt_a_t is integer range amin(TXT_A) to amax(TXT_A);
  subtype txt_b_t is integer range amin(TXT_B) to amax(TXT_B);
  subtype txt_c_t is integer range amin(TXT_C) to amax(TXT_C);
  subtype txt_d_t is integer range amin(TXT_D) to amax(TXT_D);
  subtype txt_e_t is integer range amin(TXT_E) to amax(TXT_E);
  subtype txt_f_t is integer range amin(TXT_F) to amax(TXT_F);
  type op_t is record
    kind : txt_kind_t;
    a    : txt_a_t;
    b    : txt_b_t;
    c    : txt_c_t;
    d    : txt_d_t;
    e    : txt_e_t;
    f    : txt_f_t;
  end record;
  signal hd_t    : natural range 0 to 3 := 0;
  signal hd_run  : std_logic := '0';
  signal hd_y    : unsigned(ROWU_W - 1 downto 0) := (others => '0');
  signal hd_ptr  : natural range 0 to 1023 := 0;
  signal hd_left : natural range 0 to 255 := 0;         -- program entries still to fetch
  signal hd_op   : op_t := (TXT_KIND(0), TXT_A(0), TXT_B(0), TXT_C(0), TXT_D(0), TXT_E(0), TXT_F(0));
  signal hd_opv  : std_logic := '0';                    -- hd_op holds an entry to execute
  signal hd_fcol : natural range 0 to 63 := 0;          -- field start cell
  signal hd_fi   : natural range 0 to 63 := 0;          -- cell index within the field
  signal hd_fon  : std_logic := '0';                    -- field enabled
  signal hd_fatt : unsigned(ATT_W - 1 downto 0) := (others => '0');
  signal hd_fshd : std_logic := '0';

  -- line registers: one record per layer, two banks -------------------------
  type flags_t is array (0 to NSLOT - 1) of std_logic;
  type scene_lr_t is record
    sky     : std_logic;                   -- this row is above the horizon
    hup     : unsigned(HUP_W - 1 downto 0);  -- HORIZON_Y - ys, sky rows
    sky_col : c12_t;
    post_l, post_r, beam : flags_t;
    s_post, s_board : std_logic;
    rail_in, rail_out, tie_off, bal_off : col_t;
    tie_on, far_bed : std_logic;
    grass   : c12_t;
    top_on, wall_on, chev_on, bar_on : std_logic;
    edge_g, edge_t, yel, back : col_t;
    zt      : unsigned(ZLUT_BITS - 2 downto 0);
    acc0    : signed(ACC_BITS - 1 downto 0);      -- chevron accumulator at col 0
  end record;
  constant SCENE_LR_ZERO : scene_lr_t := (
    '0', (others => '0'), (others => '0'), (others => '0'), (others => '0'), (others => '0'),
    '0', '0', (others => '0'), (others => '0'), (others => '0'), (others => '0'), '0', '0',
    (others => '0'), '0', '0', '0', '0', (others => '0'), (others => '0'), (others => '0'),
    (others => '0'), (others => '0'), (others => '0'));

  constant BAND_SCENE  : natural := 0;
  constant BAND_VISOR  : natural := 1;
  constant BAND_SHELF  : natural := 2;
  constant BAND_CALIB  : natural := 3;
  constant SHUT_OPEN   : natural := 0;
  constant SHUT_EDGE   : natural := 1;
  constant SHUT_CLOSED : natural := 2;
  type codes_t  is array (0 to CELLS - 1) of code_t;
  type attrs_t  is array (0 to CELLS - 1) of unsigned(ATT_W - 1 downto 0);
  type shadow_t is array (0 to CELLS - 1) of std_logic;
  type hud_lr_t is record
    band        : natural range 0 to 3;
    shut        : natural range 0 to 2;
    chrome_cyan : std_logic;               -- visor / shelf border row
    border_row  : std_logic;               -- calibration border row
    sight_arm, sight_vert : std_logic;
    text_on     : std_logic;
    scale2      : std_logic;               -- '1' = 4x banner line, '0' = 2x HUD line
    grow        : unsigned(2 downto 0);
    codes       : codes_t;
    attrs       : attrs_t;
    shadow      : shadow_t;
  end record;
  constant HUD_LR_ZERO : hud_lr_t := (
    0, 0, '0', '0', '0', '0', '0', '0', (others => '0'),
    (others => (others => '0')), (others => (others => '0')), (others => '0'));

  signal sl_next, sl_cur : scene_lr_t := SCENE_LR_ZERO;
  signal hl_next, hl_cur : hud_lr_t := HUD_LR_ZERO;

  -- ------------------------------------------------------------- pixel path
  signal p_acc : signed(ACC_BITS - 1 downto 0) := (others => '0');  -- chevron accumulator
  -- S1
  signal s1_k     : col_t := (others => '0');
  signal s1_left  : std_logic := '0';
  signal s1_hill  : unsigned(HILL_W - 1 downto 0) := (others => '0');
  signal s1_strip : std_logic := '0';
  signal s1_bcol  : std_logic := '0';              -- calibration border column
  signal s1_code  : code_t := (others => '0');
  signal s1_attr  : unsigned(ATT_W - 1 downto 0) := (others => '0');
  signal s1_shd   : std_logic := '0';
  signal s1_gcol  : unsigned(2 downto 0) := (others => '0');
  -- S2
  signal m_hill, m_bal, m_bed, m_white, m_red, m_rail, m_gbeh, m_wall, m_top, m_yel,
         m_chev, m_strip, m_board, m_post, m_gfront, m_sight, m_border : std_logic := '0';
  signal s2_ink, s2_shd : std_logic := '0';
  signal s2_pal : c12_t := (others => '0');
  -- layer outputs (S3 inputs)
  signal sky_col, scene_col, hud_col, chrome_col : c12_t;
  signal scene_on, hud_on, chrome_on : std_logic;
  -- S3 and delay
  type rgb_pipe_t is array (3 to L) of c12_t;
  signal p_rgb : rgb_pipe_t := (others => (others => '0'));
  signal act_d, hs_d, vs_d : std_logic_vector(1 to L) := (others => '0');

  -- value of a text-program field id: a view_t field or a frame-setup derived value
  function field_val(v : view_t; id : integer; thr, brk, all_ok : std_logic)
    return unsigned is
    variable r : unsigned(VF_W - 1 downto 0) := (others => '0');
  begin
    if id = FLD_THR_OK then
      r(0) := thr;
    elsif id = FLD_BRK_OK then
      r(0) := brk;
    elsif id = FLD_ALL_OK then
      r(0) := all_ok;
    elsif id >= 0 and id < FIELD_COUNT then
      r := view_field(v, id);
    end if;
    return r;
  end function;

  -- r_q multiplicand k of an object job: an index into OB_MULT (LUT ROM)
  function ob_const(j : fs_job_t; k : natural) return integer is
  begin
    case j is
      when J_XA | J_XB => return OB_MULT(0);
      when J_SIGN      => return OB_MULT(1 + k);
      when J_GANTRY    => return OB_MULT(7 + k);
    end case;
  end function;

  function ob_count(j : fs_job_t) return natural is
  begin
    case j is
      when J_XA | J_XB => return 1;
      when J_SIGN      => return 6;
      when J_GANTRY    => return 5;
    end case;
  end function;

  -- an upright post from (outer product, width product): culled when off screen,
  -- never thinner than 1 px (render.py _post)
  procedure post(p_out, p_w : signed; variable inner, outer : out col_t) is
    variable o, w : col_t;
  begin
    o := sat_col(shift_right(p_out, OBJ_SH));
    if o = CMAX then
      inner := to_unsigned(CMAX, COL_BITS);
      outer := to_unsigned(CMAX, COL_BITS);
    else
      w := sat_col(shift_right(p_w, OBJ_SH));
      if w = 0 then
        w := to_unsigned(1, COL_BITS);
      end if;
      outer := o;
      if o >= w then
        inner := o - w;
      else
        inner := (others => '0');
      end if;
    end if;
  end procedure;

  -- HORIZON_Y + floor(product / 2^OBJ_SH): the row of a height on an object
  function obj_row(p : signed) return rowx_t is
  begin
    return to_signed(HORIZON_Y, ROW_BITS) + resize(shift_right(p, OBJ_SH), ROW_BITS);
  end function;

  function foot_row(q : unsigned; sh : natural) return unsigned is
  begin
    return to_unsigned(HORIZON_Y, FOOT_W) + resize(shift_right(q, sh), FOOT_W);
  end function;

begin

  assert L >= 3 and L <= 8 report "RENDER_LATENCY must be 3..8" severity failure;

  -- =================================================== setup and frame setup
  frame_setup : process (clk)
    variable window : boolean;
    variable src    : view_t;
    variable pos    : unsigned(POS_W - 1 downto 0);
    variable zs     : depth_t;
    variable inner, outer, b_in, b_out : col_t;
    variable half   : unsigned(HALF_W - 1 downto 0);
    variable near   : unsigned(POS_W downto 0);
    variable zg     : signed(DEPTH_BITS downto 0);
    variable g      : gslot_t;
    variable diff   : unsigned(DIV_REM_BITS - 1 downto 0);

    procedure start_div(z : unsigned) is
    begin
      ob_z   <= resize(z, Z_BITS);
      ob_rem <= to_unsigned(REM0, DIV_REM_BITS);
      ob_q   <= (others => '0');
      ob_it  <= 0;
      fs_state <= FS_OB_DIV;
    end procedure;
  begin
    if rising_edge(clk) then
      fs_done <= '0';
      fm_p <= fm_a * fm_b;
      if rst = '1' then
        view_pend <= VIEW_ZERO;
        setup_req <= '1';
        fs_state  <= FS_IDLE;
        fs_busy   <= '0';
        fs_cycles <= (others => '0');
      else
        -- the start window: vblank with at least FRAME_SETUP_BUDGET cycles left
        window := row >= V_ACTIVE and (row < ACC_ROW or (row = ACC_ROW and col <= ACC_COL));
        if setup = '1' then
          view_pend <= vw;
          src := vw;
        else
          src := view_pend;
        end if;
        pos := view_cur.pos_mm;

        if (setup = '1' or setup_req = '1') and window then
          view_cur  <= src;
          setup_req <= '0';
          fs_state  <= FS_PF_WALK;
          fs_busy   <= '1';
          fs_i      <= 0;
          fs_cycles <= to_unsigned(1, fs_cycles'length);
          -- every slot starts empty; the jobs below fill the ones that are drawn
          for s in 0 to NSLOT - 1 loop
            f_g(s).valid <= '0';
          end loop;
          f_sign.valid <= '0';
          f_pf   <= '0';
          f_wall <= '0';
        else
          if setup = '1' then
            setup_req <= '1';                      -- outside the window: hold it
          end if;
          if fs_busy = '1' and fs_cycles /= 2 ** fs_cycles'length - 1 then
            fs_cycles <= fs_cycles + 1;
          end if;

          case fs_state is
            when FS_IDLE =>
              null;

            -- the platform drawn: the first in ROUTE whose far end is ahead
            when FS_PF_WALK =>
              if to_unsigned(ROUTE_END(fs_i), POS_W + 1) > resize(pos, POS_W + 1) then
                f_pf <= '1';
                f_pf_stp <= bool_sl(ROUTE_STOPPING(fs_i) /= 0);
                f_z_a <= to_signed(ROUTE_START(fs_i), DEPTH_BITS) - signed(resize(pos, DEPTH_BITS));
                f_z_b <= to_signed(ROUTE_END(fs_i), DEPTH_BITS) - signed(resize(pos, DEPTH_BITS));
                f_z_s <= to_signed(ROUTE_STOP_LINE(fs_i), DEPTH_BITS) - signed(resize(pos, DEPTH_BITS));
                fs_state <= FS_PF_Z;
              elsif fs_i = ROUTE_END'high then
                f_pf <= '0';
                f_xa <= (others => '0');
                f_xb <= (others => '0');
                fs_i <= 0;
                fs_state <= FS_SIGN_WALK;
              else
                fs_i <= fs_i + 1;
              end if;

            -- the wall's depth clip as two end columns, from the divider
            when FS_PF_Z =>
              if f_z_a <= CAM_Z_FAR and f_z_b >= CAM_Z_MIN then
                f_wall <= '1';
                if f_z_a < CAM_Z_MIN then
                  f_xa <= to_unsigned(CMAX, COL_BITS);     -- nearer than z_min: off screen
                  ob_job <= J_XB;
                  if f_z_b <= CAM_Z_FAR then
                    start_div(unsigned(f_z_b));
                  else
                    start_div(to_unsigned(CAM_Z_FAR, DEPTH_BITS));
                  end if;
                else
                  ob_job <= J_XA;
                  start_div(unsigned(f_z_a));
                end if;
              else
                f_wall <= '0';
                f_xa <= (others => '0');
                f_xb <= (others => '0');
                fs_i <= 0;
                fs_state <= FS_SIGN_WALK;
              end if;

            -- the next whistle sign at depth >= z_min, drawn if within z_far
            when FS_SIGN_WALK =>
              zs := to_signed(WHISTLE(fs_i), DEPTH_BITS) - signed(resize(pos, DEPTH_BITS));
              if zs >= CAM_Z_MIN then
                if zs <= CAM_Z_FAR then
                  ob_job <= J_SIGN;
                  start_div(unsigned(zs));
                else
                  fs_state <= FS_G_INIT;
                end if;
              elsif fs_i = WHISTLE'high then
                fs_state <= FS_G_INIT;
              else
                fs_i <= fs_i + 1;
              end if;

            -- first gantry at depth >= z_min: g = (((pos + z_min - 1) >> pitch) + 1) << pitch
            when FS_G_INIT =>
              near := resize(pos, POS_W + 1) + to_unsigned(CAM_Z_MIN - 1, POS_W + 1);
              fs_gz <= resize(shift_left(resize(shift_right(near, GANTRY_PITCH_LOG2), POS_W + 2) + 1,
                                         GANTRY_PITCH_LOG2) - resize(pos, POS_W + 2), GZ_W);
              fs_i <= 0;
              fs_state <= FS_G_SLOT;

            when FS_G_SLOT =>
              if fs_i = NSLOT then
                fs_state <= FS_MISC;
              elsif fs_gz <= CAM_Z_FAR then
                ob_job <= J_GANTRY;
                start_div(fs_gz);
              else
                f_g(fs_i).valid <= '0';
                fs_gz <= fs_gz + 2 ** GANTRY_PITCH_LOG2;
                fs_i <= fs_i + 1;
              end if;

            -- r_q = 2^(log2_fh + RQ_FRAC) / z, one quotient bit per clock (R17)
            when FS_OB_DIV =>
              diff := shift_left(ob_rem, 1);
              if diff >= resize(ob_z, DIV_REM_BITS) then
                ob_rem <= diff - resize(ob_z, DIV_REM_BITS);
                ob_q   <= ob_q(RQ_BITS - 2 downto 0) & '1';
              else
                ob_rem <= diff;
                ob_q   <= ob_q(RQ_BITS - 2 downto 0) & '0';
              end if;
              if ob_it = RQ_BITS - 1 then
                ob_k  <= 0;
                ob_ph <= 0;
                fs_state <= FS_OB_MUL;
              else
                ob_it <= ob_it + 1;
              end if;

            -- constant x r_q: operands in, product registered, product out
            when FS_OB_MUL =>
              case ob_ph is
                when 0 =>
                  fm_a <= to_signed(ob_const(ob_job, ob_k), FM_A_W);
                  fm_b <= signed(resize(ob_q, FM_B_W));
                  ob_ph <= 1;
                when 1 =>
                  ob_ph <= 2;
                when others =>
                  ob_raw(ob_k) <= fm_p;
                  ob_ph <= 0;
                  if ob_k = ob_count(ob_job) - 1 then
                    fs_state <= FS_OB_FIN;
                  else
                    ob_k <= ob_k + 1;
                  end if;
              end case;

            when FS_OB_FIN =>
              case ob_job is
                when J_XA =>
                  f_xa <= sat_col(shift_right(ob_raw(0), OBJ_SH));
                  ob_job <= J_XB;
                  if f_z_b <= CAM_Z_FAR then
                    start_div(unsigned(f_z_b));
                  else
                    start_div(to_unsigned(CAM_Z_FAR, DEPTH_BITS));
                  end if;
                when J_XB =>
                  f_xb <= sat_col(shift_right(ob_raw(0), OBJ_SH));
                  fs_i <= 0;
                  fs_state <= FS_SIGN_WALK;
                when J_SIGN =>
                  post(ob_raw(0), ob_raw(1), inner, outer);
                  post(ob_raw(2), ob_raw(3), b_in, b_out);
                  f_sign.valid <= '1';
                  f_sign.inner <= inner;
                  f_sign.outer <= outer;
                  f_sign.b_in  <= b_in;
                  f_sign.b_out <= b_out;
                  f_sign.foot  <= foot_row(ob_q, RQ_FRAC);
                  f_sign.btop  <= obj_row(ob_raw(4));
                  f_sign.bbot  <= obj_row(ob_raw(5));
                  fs_state <= FS_G_INIT;
                when J_GANTRY =>
                  post(ob_raw(0), ob_raw(1), inner, outer);
                  g.valid  := '1';
                  g.inner  := inner;
                  g.outer  := outer;
                  g.foot   := foot_row(ob_q, RQ_FRAC);
                  g.foot_r := g.foot;
                  g.top    := obj_row(ob_raw(2));
                  g.btop   := obj_row(ob_raw(3));
                  g.bbot   := obj_row(ob_raw(4));
                  -- painter's order (R29), and the right post standing on the platform top
                  zg := signed(resize(fs_gz, DEPTH_BITS + 1));
                  g.behind_pf := f_pf and bool_sl(zg > resize(f_z_b, DEPTH_BITS + 1));
                  if f_pf = '1' and resize(f_z_a, DEPTH_BITS + 1) <= zg
                     and zg <= resize(f_z_b, DEPTH_BITS + 1) then
                    g.foot_r := foot_row(ob_q, RQ_FRAC + PLATFORM_PLANE_SHIFT);
                  end if;
                  f_g(fs_i) <= g;
                  fs_gz <= fs_gz + 2 ** GANTRY_PITCH_LOG2;
                  fs_i <= fs_i + 1;
                  fs_state <= FS_G_SLOT;
              end case;

            -- per-frame values with no object behind them
            when FS_MISC =>
              f_dy <= (others => '0');
              if view_cur.fx_shake = '1' then
                if view_cur.frame_ctr(0) = '1' then
                  f_dy <= to_signed(SHAKE_DY, DY_W);
                else
                  f_dy <= to_signed(-SHAKE_DY, DY_W);
                end if;
              end if;
              f_flash <= view_cur.fx_flash and view_cur.frame_ctr(2);
              half := resize(shift_right(view_cur.wipe, 1), HALF_W);
              f_lo <= to_signed(WIPE_CENTRE, SH_W) - signed(resize(half, SH_W));
              f_hi <= to_signed(WIPE_CENTRE, SH_W) + signed(resize(half, SH_W));
              f_calib   <= bool_sl(view_cur.mode = M_CALIB);
              f_shutter <= bool_sl(view_cur.mode /= M_CALIB);
              f_aim_on  <= f_pf and f_pf_stp;
              f_aim     <= f_z_s + STOP_SIGHT_Z;
              f_sight   <= bool_sl((view_cur.mode = M_APPROACH or view_cur.mode = M_SCORE) and not G_3D);
              if G_3D then
                f_banner <= -1;                        -- the HUD face draws the banner
              else
                f_banner <= BANNER_LINE(banner_t'pos(view_cur.banner));
              end if;
              f_blink   <= view_cur.frame_ctr(2);
              f_thr_ok  <= bool_sl(view_cur.sw(15 downto 10) = "000000");
              f_brk_ok  <= bool_sl(view_cur.sw(9 downto 0) = "1111111111");
              fs_state <= FS_FIN;

            when FS_FIN =>
              f_all_ok <= f_thr_ok and f_brk_ok;
              fs_state <= FS_IDLE;
              fs_busy  <= '0';
              fs_done  <= '1';

            when others =>
              fs_state <= FS_IDLE;
          end case;
        end if;
      end if;
    end if;
  end process;

  -- ============================================================ line setup
  ls_start <= '1' when line_tick = '1' and (row = V_TOTAL - 1 or row < V_ACTIVE - 1) else '0';
  ls_ny    <= (others => '0') when row = V_TOTAL - 1 else row + 1;

  -- one counter for the whole line setup: from line_tick until both layers finish
  line_ctl : process (clk)
  begin
    if rising_edge(clk) then
      ls_done <= '0';
      if rst = '1' then
        ls_busy   <= '0';
        ls_ready  <= '0';
        ls_cycles <= (others => '0');
      else
        if ls_start = '1' then
          ls_busy   <= '1';
          ls_ready  <= '0';
          ls_cycles <= to_unsigned(1, ls_cycles'length);
        elsif ls_busy = '1' then
          if sc_fin = '1' and hd_fin = '1' then
            ls_busy  <= '0';
            ls_done  <= '1';
            ls_ready <= '1';
          elsif ls_cycles /= 2 ** ls_cycles'length - 1 then
            ls_cycles <= ls_cycles + 1;
          end if;
        end if;
        -- the one commit per line, while the pixel pipeline is empty
        if col = H_TOTAL - 1 and ls_ready = '1' then
          sl_cur <= sl_next;
          hl_cur <= hl_next;
          ls_ready <= '0';
        end if;
      end if;
    end if;
  end process;

  -- ------------------------------------------------ scene layer line setup
  -- A fixed schedule on sc_t (1 = the cycle after line_tick):
  --   1      ys (shake, clamp), ground or sky, r
  --   2      ZLUT read; object row compares; sky colour; multiply 0 issued
  --   3      z-derived flags (ties, grass, platform depth, stop bar); multiply 1 issued
  --   4..8   products 0..4 captured, multiplies 2..6 issued
  --   9      product 5; zt x -CX issued    10: product 6    11: accumulator start
  --   12     edges finalised; done
  scene_ls : process (clk)
    variable ys    : signed(YS_W - 1 downto 0);
    variable ysx   : rowx_t;
    variable yu    : unsigned(ROWU_W - 1 downto 0);
    variable sc    : c12_t;
    variable ztd, d : signed(DEPTH_BITS downto 0);
    variable phase : unsigned(imax(POS_W, ZLUT_BITS) downto 0);
    variable rin, rout, et, eg : col_t;
    variable top   : std_logic;
  begin
    if rising_edge(clk) then
      lm_p <= lm_a * lm_b;
      if rst = '1' then
        sc_run <= '0';
        sc_fin <= '1';
      elsif ls_start = '1' then
        sc_run <= '1';
        sc_fin <= '0';
        sc_t   <= 1;
        sc_ys  <= ls_ny;                 -- the screen row; the scene row is set at t = 1
      elsif sc_run = '1' then
        if sc_t /= 15 then
          sc_t <= sc_t + 1;
        end if;
        case sc_t is
          when 1 =>
            -- the scene row this screen row shows; under a shake the rows the
            -- scene moved away from repeat the last scene row
            ys := signed(resize(sc_ys, YS_W)) + resize(f_dy, YS_W);
            if ys < VIEW_TOP then ys := to_signed(VIEW_TOP, YS_W); end if;
            if ys > VIEW_BOT then ys := to_signed(VIEW_BOT, YS_W); end if;
            yu := unsigned(ys(ROWU_W - 1 downto 0));
            sc_ys <= yu;
            if yu > HORIZON_Y then
              sc_gnd <= '1';
              sc_r   <= resize(yu - HORIZON_Y, R_W);
            else
              sc_gnd <= '0';
              sc_r   <= (others => '0');
            end if;
          when 2 =>
            sc_z <= to_unsigned(ZLUT(to_integer(sc_r)), ZLUT_BITS);     -- ZLUT: LUT ROM
            ysx := signed(resize(sc_ys, ROW_BITS));
            for s in 0 to NSLOT - 1 loop
              sl_next.post_l(s) <= f_g(s).valid and bool_sl(f_g(s).top <= ysx
                                   and ysx <= signed(resize(f_g(s).foot, ROW_BITS)));
              sl_next.post_r(s) <= f_g(s).valid and bool_sl(f_g(s).top <= ysx
                                   and ysx <= signed(resize(f_g(s).foot_r, ROW_BITS)));
              sl_next.beam(s)   <= f_g(s).valid and bool_sl(f_g(s).btop <= ysx
                                   and ysx <= f_g(s).bbot);
            end loop;
            sl_next.s_post  <= f_sign.valid and bool_sl(f_sign.bbot <= ysx
                               and ysx <= signed(resize(f_sign.foot, ROW_BITS)));
            sl_next.s_board <= f_sign.valid and bool_sl(f_sign.btop <= ysx and ysx <= f_sign.bbot);
            sc := c12(SKY_BANDS(0, 1));
            for b in SKY_BANDS'range(1) loop
              if sc_ys >= SKY_BANDS(b, 0) then
                sc := c12(SKY_BANDS(b, 1));
              end if;
            end loop;
            sl_next.sky_col <= sc;
            sl_next.sky <= not sc_gnd;
            if sc_gnd = '0' then
              sl_next.hup <= resize(to_unsigned(HORIZON_Y, ROWU_W) - sc_ys, HUP_W);
            else
              sl_next.hup <= (others => '0');
            end if;
            lm_a <= signed(resize(sc_r, LM_A_W));
            lm_b <= to_signed(LM_K(0), LM_B_W);
          when 3 =>
            sc_zt <= resize(shift_right(sc_z, PLATFORM_PLANE_SHIFT), ZLUT_BITS - 1);
            -- one 25-bit add serves ties and grass: a bit-select of it is depth mod pitch
            phase := resize(sc_z, phase'length) + resize(view_cur.pos_mm, phase'length);
            if sc_r < R_TIE_MIN then
              sl_next.far_bed <= '1';
              sl_next.tie_on  <= '0';
            else
              sl_next.far_bed <= '0';
              sl_next.tie_on  <= bool_sl(phase(TIE_PITCH_LOG2 - 1 downto TIE_LEN_LOG2) = 0);
            end if;
            if sc_r < R_GRASS_MIN then
              sl_next.grass <= c12(COL_EMBANKMENT_FAR);
            elsif phase(GRASS_PITCH_LOG2 - 1) = '1' then
              sl_next.grass <= c12(COL_EMBANKMENT_DARK);
            else
              sl_next.grass <= c12(COL_EMBANKMENT);
            end if;
            -- the platform top in this row: depth ZLUT >> 1 (plane CAM_H / 2 below the eye)
            ztd := signed(resize(shift_right(sc_z, PLATFORM_PLANE_SHIFT), DEPTH_BITS + 1));
            top := f_pf and bool_sl(resize(f_z_a, DEPTH_BITS + 1) <= ztd
                                    and ztd <= resize(f_z_b, DEPTH_BITS + 1));
            sl_next.top_on  <= top;
            sl_next.chev_on <= '0';
            sc_dz <= (others => '0');
            if top = '1' and f_aim_on = '1' then
              d := ztd - resize(f_aim, DEPTH_BITS + 1);
              if d < 0 then d := -d; end if;
              sc_dz <= resize(unsigned(d), DEPTH_BITS);
              sl_next.chev_on <= bool_sl(d <= CHEV_HALF);
            end if;
            -- the stop bar: ground rows within STOP_BAR_HALF of the aim depth
            sl_next.bar_on <= '0';
            if f_aim_on = '1' then
              d := signed(resize(sc_z, DEPTH_BITS + 1)) - resize(f_aim, DEPTH_BITS + 1);
              sl_next.bar_on <= bool_sl(d >= -STOP_BAR_HALF and d <= STOP_BAR_HALF);
            end if;
            lm_a <= signed(resize(sc_r, LM_A_W));
            lm_b <= to_signed(LM_K(1), LM_B_W);
          when 4 to 8 =>
            sc_raw(sc_t - 4) <= lm_p;
            lm_a <= signed(resize(sc_r, LM_A_W));
            lm_b <= to_signed(LM_K(sc_t - 2), LM_B_W);
          when 9 =>
            sc_raw(5) <= lm_p;
            lm_a <= signed(resize(sc_zt, LM_A_W));
            lm_b <= to_signed(-CX, LM_B_W);
          when 10 =>
            sc_raw(6) <= lm_p;
          when 11 =>
            -- (col - CX) * zt at col 0 with the depth offset folded in (carry-in 2):
            -- bit (FOCAL_SH + CHEV_LOG2) of acc is bit 0 of ((acc0 >> FOCAL_SH) + dz) >> CHEV_LOG2
            sl_next.acc0 <= resize(lm_p + shift_left(resize(signed('0' & sc_dz), LM_P_W), FOCAL_SH),
                                   ACC_BITS);
            sl_next.zt <= sc_zt;
          when 12 =>
            rin  := sat_col(shift_right(sc_raw(0), LAT_SH));
            rout := sat_col(shift_right(sc_raw(1), LAT_SH));
            if rin = CMAX then
              rout := rin;                        -- culled: the inner edge is off screen
            elsif rout <= rin then
              rout := rin + 1;                    -- never thinner than 1 px
            end if;
            sl_next.rail_in  <= rin;
            sl_next.rail_out <= rout;
            sl_next.tie_off  <= sat_col(shift_right(sc_raw(2), LAT_SH));
            sl_next.bal_off  <= sat_col(shift_right(sc_raw(3), LAT_SH));
            if f_pf = '1' then
              et := sat_col(shift_right(sc_raw(4), PF_SH));
              eg := sat_col(shift_right(sc_raw(4), LAT_SH));
              sl_next.edge_t  <= et;
              sl_next.edge_g  <= eg;
              sl_next.yel     <= sat_col(shift_right(sc_raw(5), PF_SH));
              sl_next.back    <= sat_col(shift_right(sc_raw(6), PF_SH));
              sl_next.wall_on <= f_wall and bool_sl(et > eg);
            else
              sl_next.edge_t  <= (others => '0');
              sl_next.edge_g  <= (others => '0');
              sl_next.yel     <= (others => '0');
              sl_next.back    <= (others => '0');
              sl_next.wall_on <= '0';
            end if;
            if sc_gnd = '0' then                  -- sky rows draw none of the ground
              sl_next.top_on  <= '0';
              sl_next.wall_on <= '0';
              sl_next.chev_on <= '0';
              sl_next.bar_on  <= '0';
            end if;
            sc_run <= '0';
            sc_fin <= '1';
          when others =>
            null;
        end case;
      end if;
    end if;
  end process;

  -- -------------------------------------------------- hud layer line setup
  -- t = 1: band, shutter, sight rows, find the text line (all lines compared at
  -- once), clear the buffer. Then one program entry per cycle: fetch (ROM read
  -- into hd_op) and, a cycle later, execute (write one line-buffer cell).
  -- Entry fields are unpacked by bit-select: the program words hold packed
  -- 4-bit attributes, 6-bit codes and the enable mask with blink/shadow flags.
  hud_ls : process (clk)
    variable y      : unsigned(ROWU_W - 1 downto 0);
    variable ys     : signed(SH_W - 1 downto 0);
    variable found  : integer;
    variable lo_e, hi_e : signed(SH_W - 1 downto 0);
    variable v, sh  : unsigned(VF_W - 1 downto 0);
    variable fl     : unsigned(FL_W - 1 downto 0);
    variable cd     : code_t;
    variable att    : unsigned(ATT_W - 1 downto 0);
    variable blank  : boolean;
    variable en    : boolean;
    variable cidx   : integer;
    variable up     : std_logic;
    variable first, last : integer;
  begin
    if rising_edge(clk) then
      if rst = '1' then
        hd_run <= '0';
        hd_fin <= '1';
        hd_opv <= '0';
      elsif ls_start = '1' then
        hd_run <= '1';
        hd_fin <= '0';
        hd_t   <= 1;
        hd_y   <= ls_ny;
        hd_opv <= '0';
      elsif hd_run = '1' then
        y := hd_y;
        if hd_t = 1 then
          hd_t <= 2;
          if f_calib = '1' then
            hl_next.band <= BAND_CALIB;
          elsif y <= VISOR_BOT then
            hl_next.band <= BAND_VISOR;
          elsif y >= SHELF_TOP then
            hl_next.band <= BAND_SHELF;
          else
            hl_next.band <= BAND_SCENE;
          end if;
          hl_next.chrome_cyan <= bool_sl((y <= VISOR_BOT and y > VISOR_BOT - VISOR_BORDER_ROWS)
                                         or (y >= SHELF_TOP and y < SHELF_TOP + SHELF_BORDER_ROWS));
          hl_next.border_row <= bool_sl(y < CALIB_BORDER or y >= V_ACTIVE - CALIB_BORDER);
          -- departure shutter (R18, R28): rows lo .. hi-1 show the game
          ys := signed(resize(y, SH_W));
          lo_e := f_lo - WIPE_EDGE_ROWS;
          hi_e := f_hi + WIPE_EDGE_ROWS;
          if f_shutter = '0' or (f_lo <= ys and ys < f_hi) then
            hl_next.shut <= SHUT_OPEN;
          elsif (lo_e <= ys and ys < f_lo) or (f_hi <= ys and ys < hi_e) then
            hl_next.shut <= SHUT_EDGE;
          else
            hl_next.shut <= SHUT_CLOSED;
          end if;
          -- the stop sight (R25, R27): rows against per-camera constants
          hl_next.sight_arm <= f_sight and bool_sl(
            (y >= CAM_SIGHT_FAR - SIGHT_ARM_HALF_ROWS and y <= CAM_SIGHT_FAR + SIGHT_ARM_HALF_ROWS) or
            (y >= CAM_SIGHT_NEAR - SIGHT_ARM_HALF_ROWS and y <= CAM_SIGHT_NEAR + SIGHT_ARM_HALF_ROWS));
          hl_next.sight_vert <= f_sight and bool_sl(
            y >= CAM_SIGHT_FAR - SIGHT_ARM_HALF_ROWS and y <= CAM_SIGHT_NEAR + SIGHT_ARM_HALF_ROWS);
          -- the text line crossing this row: screen lines in order, then the banner
          if f_calib = '1' then
            first := SCREEN_CALIB_FIRST;
            last  := SCREEN_CALIB_FIRST + SCREEN_CALIB_COUNT - 1;
          else
            first := SCREEN_DRIVE_FIRST;
            last  := SCREEN_DRIVE_FIRST + SCREEN_DRIVE_COUNT - 1;
          end if;
          found := -1;
          for i in TLINE_Y0'range loop
            if ((i >= first and i <= last) or i = f_banner) and i /= G_SKIP_LINE
               and y >= TLINE_Y0(i) and y < TLINE_Y0(i) + 8 * 2 ** TLINE_SCALE(i) then
              found := i;
            end if;
          end loop;
          hl_next.codes  <= (others => code(GLYPH_SPACE));
          hl_next.attrs  <= (others => (others => '0'));
          hl_next.shadow <= (others => '0');
          if found < 0 then
            hl_next.text_on <= '0';
            hl_next.scale2  <= '0';
            hl_next.grow    <= (others => '0');
            hd_left <= 0;
          else
            hl_next.text_on <= '1';
            hl_next.scale2  <= bool_sl(TLINE_SCALE(found) = 2);
            hl_next.grow    <= resize(shift_right(y - TLINE_Y0(found), TLINE_SCALE(found)), 3);
            hd_ptr  <= TLINE_START(found);
            hd_left <= TLINE_LEN(found);
          end if;
        else
          -- fetch
          if hd_left > 0 then
            hd_op  <= (TXT_KIND(hd_ptr), TXT_A(hd_ptr), TXT_B(hd_ptr), TXT_C(hd_ptr),
                       TXT_D(hd_ptr), TXT_E(hd_ptr), TXT_F(hd_ptr));    -- text program: LUT ROM
            hd_opv <= '1';
            hd_ptr <= hd_ptr + 1;
            hd_left <= hd_left - 1;
          else
            hd_opv <= '0';
          end if;
          -- execute
          if hd_opv = '1' then
            if hd_op.kind = TK_FIELD then
              -- a: start cell, b: attr or -1, c: attr-select field, d: packed attrs,
              -- e: enable field or -1, f: enable mask | blink << 16 | shadow << 17
              fl := to_unsigned(hd_op.f, FL_W);
              en := true;
              if hd_op.e >= 0 then
                v := field_val(view_cur, hd_op.e, f_thr_ok, f_brk_ok, f_all_ok);
                if (v and resize(fl(TXT_MASK_BITS - 1 downto 0), VF_W)) = 0 then
                  en := false;
                end if;
              end if;
              if fl(TXT_BLINK_BIT) = '1' and f_blink = '0' then
                en := false;
              end if;
              hd_fon <= bool_sl(en);
              if hd_op.c >= 0 then
                v := field_val(view_cur, hd_op.c, f_thr_ok, f_brk_ok, f_all_ok);
                sh := shift_right(to_unsigned(hd_op.d, VF_W), ATT_W * to_integer(v(1 downto 0)));
                att := sh(ATT_W - 1 downto 0);
              else
                att := to_unsigned(hd_op.b, ATT_W);
              end if;
              hd_fatt <= att;
              hd_fshd <= fl(TXT_SHADOW_BIT);
              hd_fcol <= hd_op.a;
              hd_fi   <= 0;
            else
              hd_fi <= hd_fi + 1;
              if hd_fon = '1' then
                att := hd_fatt;
                cd := code(GLYPH_SPACE);
                case hd_op.kind is
                  when TK_CODE =>
                    cd := code(hd_op.a);
                  when TK_SEL =>
                    v := field_val(view_cur, hd_op.a, f_thr_ok, f_brk_ok, f_all_ok);
                    sh := shift_right(to_unsigned(hd_op.b, VF_W), GCB * to_integer(v(1 downto 0)));
                    cd := sh(GCB - 1 downto 0);
                  when TK_DIG =>
                    v := field_val(view_cur, hd_op.a, f_thr_ok, f_brk_ok, f_all_ok);
                    sh := shift_right(v, BCD_W * hd_op.b);
                    cd := resize(sh(BCD_W - 1 downto 0), GCB);  -- a BCD digit is its own glyph code
                    if hd_op.c >= 0 then
                      blank := true;
                      for n in 0 to BCD_N - 1 loop
                        if n >= hd_op.b and n <= hd_op.c and v(BCD_W * n + BCD_W - 1 downto BCD_W * n) /= 0 then
                          blank := false;
                        end if;
                      end loop;
                      if blank then
                        cd := code(GLYPH_SPACE);
                      end if;
                    end if;
                  when TK_NOTCH =>
                    v := field_val(view_cur, hd_op.a, f_thr_ok, f_brk_ok, f_all_ok);
                    if v > hd_op.b then
                      cd := code(GLYPH_BLOCK);
                    else
                      cd := code(GLYPH_BOX);
                      att := to_unsigned(A_DIM, ATT_W);
                    end if;
                  when TK_RCP =>
                    up := view_cur.sw(hd_op.a);
                    if up = '1' then
                      cd := code(GLYPH_BANG);
                    else
                      cd := code(GLYPH_DOT);
                    end if;
                    if up = bool_sl(hd_op.b = 1) then
                      att := to_unsigned(C_A_GREEN, ATT_W);
                    else
                      att := to_unsigned(C_A_RED, ATT_W);
                      if f_blink = '0' then
                        cd := code(GLYPH_SPACE);           -- a wrong switch blinks
                      end if;
                    end if;
                  when others =>
                    null;
                end case;
                cidx := hd_fcol + hd_fi;
                if cidx < CELLS then
                  hl_next.codes(cidx)  <= cd;
                  hl_next.attrs(cidx)  <= att;
                  hl_next.shadow(cidx) <= hd_fshd;
                end if;
              end if;
            end if;
          end if;
          if hd_left = 0 and hd_opv = '0' then
            hd_run <= '0';
            hd_fin <= '1';
          end if;
        end if;
      end if;
    end if;
  end process;

  -- ============================================================ pixel path
  -- S1: column-derived values ---------------------------------------------
  pix_s1 : process (clk)
    variable cell : natural range 0 to 63;
  begin
    if rising_edge(clk) then
      if col >= CX then
        s1_k <= resize(col - CX, COL_BITS);
        s1_left <= '0';
      else
        s1_k <= resize(CX - col, COL_BITS);
        s1_left <= '1';
      end if;
      if col < H_ACTIVE then
        s1_hill <= to_unsigned(HILL(to_integer(shift_right(col, HILL_COL_SHIFT))), HILL_W);  -- LUT ROM
      else
        s1_hill <= (others => '0');
      end if;
      s1_bcol <= bool_sl(col < CALIB_BORDER or col >= H_ACTIVE - CALIB_BORDER);
      -- chevron accumulator: loaded at the commit, steps by zt each active column
      s1_strip <= p_acc(FOCAL_SH + CHEV_LOG2);
      if col = H_TOTAL - 1 and ls_ready = '1' then
        p_acc <= sl_next.acc0;
      elsif col < H_ACTIVE then
        p_acc <= p_acc + signed(resize(sl_cur.zt, ACC_BITS));
      end if;
      -- text: cell = col >> (3 + scale), glyph column = (col >> scale) & 7
      if hl_cur.scale2 = '1' then
        cell := to_integer(col(9 downto 5));
        s1_gcol <= col(4 downto 2);
      else
        cell := to_integer(col(9 downto 4));
        s1_gcol <= col(3 downto 1);
      end if;
      if cell < CELLS then
        s1_code <= hl_cur.codes(cell);
        s1_attr <= hl_cur.attrs(cell);
        s1_shd  <= hl_cur.shadow(cell);
      else
        s1_code <= code(GLYPH_SPACE);
        s1_attr <= (others => '0');
        s1_shd  <= '0';
      end if;
    end if;
  end process;

  -- S2: comparators and masks ---------------------------------------------
  pix_s2 : process (clk)
    variable k : col_t;
    variable left, right : std_logic;
    variable posts, gb, gf, top : std_logic;
    variable frow, orow : unsigned(7 downto 0);
    variable b : natural range 0 to 7;
  begin
    if rising_edge(clk) then
      k := s1_k;
      left := s1_left;
      right := not s1_left;
      -- sky layer
      m_hill <= bool_sl(sl_cur.hup < s1_hill);
      -- scene layer: the ground
      m_bal   <= bool_sl(k < sl_cur.bal_off);
      m_bed   <= bool_sl(k < sl_cur.tie_off);
      m_white <= sl_cur.bar_on and bool_sl(k < sl_cur.rail_in);
      m_red   <= sl_cur.bar_on and bool_sl(k >= sl_cur.rail_out and k < sl_cur.bal_off);
      m_rail  <= bool_sl(k >= sl_cur.rail_in and k < sl_cur.rail_out);
      m_wall  <= sl_cur.wall_on and right and bool_sl(k >= sl_cur.edge_g and k < sl_cur.edge_t
                                                      and k >= f_xb and k <= f_xa);
      top := sl_cur.top_on and right and bool_sl(k >= sl_cur.edge_t and k < sl_cur.back);
      m_top   <= top;
      m_yel   <= top and bool_sl(k < sl_cur.yel);
      m_chev  <= top and sl_cur.chev_on and bool_sl(k >= sl_cur.yel);
      m_strip <= s1_strip;
      -- scene layer: gantries (under the platform when behind it, R29) and the sign
      gb := '0';
      gf := '0';
      for s in 0 to NSLOT - 1 loop
        posts := bool_sl(k >= f_g(s).inner and k < f_g(s).outer);
        if (sl_cur.post_l(s) and left and posts) = '1' or (sl_cur.post_r(s) and right and posts) = '1'
           or (sl_cur.beam(s) = '1' and k < f_g(s).outer) then
          if f_g(s).behind_pf = '1' then
            gb := '1';
          else
            gf := '1';
          end if;
        end if;
      end loop;
      m_gbeh   <= gb;
      m_gfront <= gf;
      m_board  <= sl_cur.s_board and left and bool_sl(k >= f_sign.b_in and k < f_sign.b_out);
      m_post   <= sl_cur.s_post and left and bool_sl(k >= f_sign.inner and k < f_sign.outer);
      -- hud layer: the sight bracket (fixed per camera) and the glyph rows
      m_sight  <= hl_cur.sight_vert and (bool_sl(k > CAM_SIGHT_KV - SIGHT_STROKE_W and k <= CAM_SIGHT_KV)
                  or (hl_cur.sight_arm and bool_sl(k > CAM_SIGHT_KV - SIGHT_ARM_LEN and k <= CAM_SIGHT_KV)));
      m_border <= s1_bcol or hl_cur.border_row;
      frow := to_unsigned(FONT(to_integer(s1_code), to_integer(hl_cur.grow)), 8);       -- LUT ROM
      orow := to_unsigned(FONT_OUT(to_integer(s1_code), to_integer(hl_cur.grow)), 8);   -- LUT ROM
      b := 7 - to_integer(s1_gcol);
      s2_ink <= frow(b);
      s2_shd <= orow(b) and s1_shd;
      s2_pal <= c12(HUD_PALETTE(to_integer(s1_attr)));                                  -- LUT ROM
    end if;
  end process;

  -- S3 inputs: the layers -------------------------------------------------
  sky_layer : process (all)
  begin
    if m_hill = '1' then
      sky_col <= c12(COL_HILL);
    else
      sky_col <= sl_cur.sky_col;
    end if;
  end process;

  scene_layer : process (all)
    variable c : c12_t;
    variable en : std_logic;
  begin
    if sl_cur.sky = '1' then
      -- above the horizon the scene is only the gantries and the sign
      en := m_gbeh or m_board or m_post or m_gfront;
      c := c12(COL_GANTRY);
      if m_board = '1' then c := c12(COL_SIGN_BOARD); end if;
      if m_post = '1' then c := c12(COL_SIGN_POST); end if;
      if m_gfront = '1' then c := c12(COL_GANTRY); end if;
    else
      en := '1';
      c := sl_cur.grass;
      if m_bal = '1' then c := c12(COL_BALLAST); end if;
      if m_bed = '1' then
        if sl_cur.far_bed = '1' then
          c := c12(COL_TIE_FAR);
        elsif sl_cur.tie_on = '1' then
          c := c12(COL_TIE);
        end if;
      end if;
      if m_white = '1' then c := c12(COL_STOP_WHITE); end if;
      if m_red = '1' then c := c12(COL_STOP_RED); end if;
      if m_rail = '1' then c := c12(COL_RAIL); end if;
      if m_gbeh = '1' then c := c12(COL_GANTRY); end if;
      if m_wall = '1' then c := c12(COL_WALL); end if;
      if m_top = '1' then c := c12(COL_PLATFORM); end if;
      if m_yel = '1' then c := c12(COL_YELLOW); end if;
      if m_chev = '1' then
        if m_strip = '1' then c := c12(COL_CHEV_RED); else c := c12(COL_CHEV_WHITE); end if;
      end if;
      if m_board = '1' then c := c12(COL_SIGN_BOARD); end if;
      if m_post = '1' then c := c12(COL_SIGN_POST); end if;
      if m_gfront = '1' then c := c12(COL_GANTRY); end if;
    end if;
    scene_col <= c;
    scene_on  <= en;
  end process;

  -- the chrome (shutter, calibration terminal, visor, shelf) and the HUD marks
  hud_layer : process (all)
  begin
    chrome_on <= '1';
    if hl_cur.shut = SHUT_CLOSED then
      chrome_col <= c12(COL_SHUTTER);
    elsif hl_cur.shut = SHUT_EDGE then
      chrome_col <= c12(COL_GOLD);
    elsif hl_cur.band = BAND_CALIB then
      if m_border = '1' then
        if (f_all_ok and f_blink) = '1' then
          chrome_col <= c12(COL_GOLD);
        else
          chrome_col <= c12(COL_CYAN);
        end if;
      else
        chrome_col <= c12(COL_TERM);
      end if;
    elsif hl_cur.band = BAND_VISOR then
      if hl_cur.chrome_cyan = '1' then chrome_col <= c12(COL_CYAN); else chrome_col <= c12(COL_VISOR); end if;
    elsif hl_cur.band = BAND_SHELF then
      if hl_cur.chrome_cyan = '1' then chrome_col <= c12(COL_CYAN); else chrome_col <= c12(COL_SHELF); end if;
    else
      chrome_on  <= '0';
      chrome_col <= (others => '0');
    end if;
    -- text over everything while the shutter is open; the sight only over the scene
    hud_on  <= '0';
    hud_col <= (others => '0');
    if hl_cur.shut = SHUT_OPEN and hl_cur.text_on = '1' and s2_ink = '1' then
      hud_on  <= '1';
      hud_col <= s2_pal;
    elsif hl_cur.shut = SHUT_OPEN and hl_cur.text_on = '1' and s2_shd = '1' then
      hud_on  <= '1';
      hud_col <= c12(HUD_PALETTE(A_SHADOW));
    elsif hl_cur.shut = SHUT_OPEN and hl_cur.band = BAND_SCENE and m_sight = '1' then
      hud_on  <= '1';
      hud_col <= c12(COL_SIGHT);
    end if;
  end process;

  -- S3: composition -------------------------------------------------------
  pix_s3 : process (clk)
    variable c : c12_t;
  begin
    if rising_edge(clk) then
      if G_HUD2 then
        -- Stage 5c (hud2.compose's base): the strip's sky and the open view from
        -- ext_scene, the doors black, their leading edge gold; the shelf and the
        -- calibration page are gpu_hud's own; no text, no sight, no flash (gpu_hud
        -- draws the face over this and flashes after it)
        c := (others => '0');
        if hl_cur.band = BAND_VISOR then
          c := ext_scene;
        elsif hl_cur.band = BAND_SCENE then
          if hl_cur.shut = SHUT_EDGE then
            c := c12(COL_GOLD);
          elsif hl_cur.shut /= SHUT_CLOSED then
            c := ext_scene;
          end if;
        end if;
      elsif chrome_on = '1' then
        c := chrome_col;
      elsif G_3D and hl_cur.band = BAND_SCENE then
        c := ext_scene;
      elsif scene_on = '1' then
        c := scene_col;
      else
        c := sky_col;
      end if;
      if hud_on = '1' and not G_HUD2 then
        c := hud_col;
      end if;
      if G_3D and not G_HUD2 and ext_face_on = '1' and hl_cur.shut = SHUT_OPEN and hl_cur.band /= BAND_CALIB then
        c := ext_face;
      end if;
      if f_flash = '1' and not G_HUD2 then
        c := c or c12(FLASH_MASK);
      end if;
      if act_d(2) = '0' then
        c := (others => '0');
      end if;
      p_rgb(3) <= c;
      for s in 4 to L loop
        p_rgb(s) <= p_rgb(s - 1);
      end loop;
      act_d <= active & act_d(1 to L - 1);
      hs_d  <= hsync_in & hs_d(1 to L - 1);
      vs_d  <= vsync_in & vs_d(1 to L - 1);
      if rst = '1' then
        act_d <= (others => '0');
        hs_d  <= (others => SYNC_OFF_LVL);
        vs_d  <= (others => SYNC_OFF_LVL);
      end if;
    end if;
  end process;

  rgb   <= p_rgb(L);
  vw_cur <= view_cur;
  hsync <= hs_d(L);
  vsync <= vs_d(L);

end architecture;
