-- gpu_hud_pkg: the Stage 5c HUD's hand-written types (design section 22.6, ruling
-- R133): the HUD state hud2.step keeps, the frame tables the sequencer writes and
-- the line rasterisers read (packed into words for LUT RAM), and small helpers.
--
-- Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: none.
--
-- Equals the twin's state and table layouts (hud2.State less lt; hudseq.SRow, RRow).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package gpu_hud_pkg is

  -- hud2.State less lt (always 0 in hud2.step): the needle's two followers (fine
  -- units), the banner on show and its age, frames in M_RESULT (both saturating)
  type hud_state_t is record
    m   : unsigned(15 downto 0);
    nd  : unsigned(15 downto 0);
    ban : unsigned(3 downto 0);
    bt  : unsigned(7 downto 0);
    rt  : unsigned(7 downto 0);
  end record;
  constant HUD_RESET : hud_state_t := (m => (others => '0'), nd => (others => '0'),
                                       ban => (others => '0'), bt => (others => '0'),
                                       rt => (others => '0'));

  -- the registers the program's geometry follows: 1 lo, 2 hi (the doors), 3 hh (the
  -- result panel's half height), 4 w (the start bar's fill); 0 reads as 0
  type hud_regs_t is array (0 to 4) of signed(11 downto 0);
  -- the BCD fields digit tokens read (hudpack.DIG_FIELDS order)
  type hud_bcd_t is array (0 to 7) of unsigned(23 downto 0);

  -- ---- the frame tables (hudseq): sizes, the run RAM's lists
  -- gpu_hud's pixel timing after its look-ahead beam shows a column: the line buffers'
  -- pixel, the base it takes, its output
  constant HUD_LINES_LAT : natural := 3;
  constant HUD_BASE_LAT  : natural := 5;
  constant HUD_FACE_LAT  : natural := 23;
  -- the row whose column 0 steps the state and starts the frame setups: after
  -- densha_render's window for latching the frame's view (vw_cur) closes at row 611
  -- (its ACC_ROW), so the HUD is set up from the view the frame is drawn with;
  -- rows 612 .. 626 leave 15,840 cycles for the sequencer's 2,990 at worst
  constant HUD_STEP_ROW  : natural := 612;

  constant SHAPE_SLOTS : natural := 128;
  constant RUN_SLOTS   : natural := 64;
  constant CELL_SLOTS  : natural := 512;
  constant ZCELL_SLOTS : natural := 64;
  type nat4_t is array (0 to 3) of natural;
  constant LIST_BASE : nat4_t := (56, 0, 48, 60);   -- plate, under, over, z (hudseq.LIST_BASE)
  constant LIST_MAX  : nat4_t := (4, 48, 8, 4);
  type cnt4_t is array (0 to 3) of unsigned(5 downto 0);

  -- a shape row: disc, y0, y1, xl, sl, xr, sr, grad, colour (hudseq.SRow)
  type srow_t is record
    disc   : std_logic;
    y0, y1 : signed(11 downto 0);
    xl, xr : signed(15 downto 0);
    sl, sr : signed(5 downto 0);
    grad   : unsigned(5 downto 0);
    colour : unsigned(11 downto 0);
  end record;
  constant SROW_W : natural := 1 + 12 + 12 + 16 + 16 + 6 + 6 + 6 + 12;
  function pack(r : srow_t) return std_logic_vector;
  function unpack(v : std_logic_vector(SROW_W - 1 downto 0)) return srow_t;

  -- a run row (hudseq.RRow); vs2, hs2: vscale, hscale 2
  type rrow_t is record
    face       : unsigned(2 downto 0);
    y          : signed(11 downto 0);
    c0         : unsigned(8 downto 0);
    n          : unsigned(5 downto 0);
    fill       : unsigned(5 downto 0);
    clip       : std_logic;
    cx0, cx1   : unsigned(9 downto 0);
    cy0, cy1   : signed(11 downto 0);
    vs2, hs2   : std_logic;
  end record;
  constant RROW_W : natural := 3 + 12 + 9 + 6 + 6 + 1 + 10 + 10 + 12 + 12 + 1 + 1;
  function pack(r : rrow_t) return std_logic_vector;
  function unpack(v : std_logic_vector(RROW_W - 1 downto 0)) return rrow_t;

  -- a cell: its x and glyph code
  constant CELL_W : natural := 11 + 6;

  -- c at 1/2 over black, per 4-bit channel (hud2.half)
  function half(c : unsigned(11 downto 0)) return unsigned;

end package;

package body gpu_hud_pkg is

  function pack(r : srow_t) return std_logic_vector is
  begin
    return r.disc & std_logic_vector(r.y0) & std_logic_vector(r.y1) & std_logic_vector(r.xl)
           & std_logic_vector(r.xr) & std_logic_vector(r.sl) & std_logic_vector(r.sr)
           & std_logic_vector(r.grad) & std_logic_vector(r.colour);
  end function;

  function unpack(v : std_logic_vector(SROW_W - 1 downto 0)) return srow_t is
    variable r : srow_t;
  begin
    r.disc   := v(86);
    r.y0     := signed(v(85 downto 74));
    r.y1     := signed(v(73 downto 62));
    r.xl     := signed(v(61 downto 46));
    r.xr     := signed(v(45 downto 30));
    r.sl     := signed(v(29 downto 24));
    r.sr     := signed(v(23 downto 18));
    r.grad   := unsigned(v(17 downto 12));
    r.colour := unsigned(v(11 downto 0));
    return r;
  end function;

  function pack(r : rrow_t) return std_logic_vector is
  begin
    return std_logic_vector(r.face) & std_logic_vector(r.y) & std_logic_vector(r.c0)
           & std_logic_vector(r.n) & std_logic_vector(r.fill) & r.clip
           & std_logic_vector(r.cx0) & std_logic_vector(r.cx1) & std_logic_vector(r.cy0)
           & std_logic_vector(r.cy1) & r.vs2 & r.hs2;
  end function;

  function unpack(v : std_logic_vector(RROW_W - 1 downto 0)) return rrow_t is
    variable r : rrow_t;
  begin
    r.face := unsigned(v(82 downto 80));
    r.y    := signed(v(79 downto 68));
    r.c0   := unsigned(v(67 downto 59));
    r.n    := unsigned(v(58 downto 53));
    r.fill := unsigned(v(52 downto 47));
    r.clip := v(46);
    r.cx0  := unsigned(v(45 downto 36));
    r.cx1  := unsigned(v(35 downto 26));
    r.cy0  := signed(v(25 downto 14));
    r.cy1  := signed(v(13 downto 2));
    r.vs2  := v(1);
    r.hs2  := v(0);
    return r;
  end function;

  function half(c : unsigned(11 downto 0)) return unsigned is
  begin
    return shift_right(c, 1) and x"777";
  end function;

end package body;
