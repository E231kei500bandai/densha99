-- densha_pkg: hand-written shared types for Densha 99 (architecture §5).
--
-- Drafted with generative AI (Claude Opus, Stage 1 coder session) for the
-- CPE 487 final project; no course starting point.
--
-- The enum orders below are the encoding and match tools/densha/view.py.
-- view_field() numbers the view_t fields in record order (0 .. VIEW_FIELDS-1);
-- the generated densha_const_pkg names those numbers FLD_<NAME>.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package densha_pkg is

  type mode_t   is (M_CALIB, M_DEPART, M_RUN, M_APPROACH, M_SCORE, M_RESULT);
  type aspect_t is (A_GREEN, A_YELLOW, A_RED, A_CURVE);   -- A_CURVE: R140
  type banner_t is (BN_NONE, BN_CONTROLLER_READY, BN_READY_GO, BN_BRAKE_ZONE,
                    BN_PERFECT, BN_GREAT, BN_LATE, BN_SHORT, BN_OVERRUN,
                    BN_PASS_OK, BN_EMERGENCY, BN_ATS, BN_TIME_OVER,
                    BN_STATION_AHEAD,                      -- R139
                    BN_PASS_MISS);                         -- R152 (BN_PASS_OK: the buffer's slot)
  type jingle_t is (J_NONE, J_DEPART, J_VICTORY, J_FAIL);

  type view_t is record                      -- everything a frame is drawn from
    mode       : mode_t;
    frame_ctr  : unsigned(7 downto 0);
    pos_mm     : unsigned(23 downto 0);
    leg        : std_logic;
    speed_bcd  : unsigned(11 downto 0);
    dist_bcd   : unsigned(15 downto 0);
    err_bcd    : unsigned(11 downto 0);
    err_over   : std_logic;
    dock       : std_logic;
    sw         : std_logic_vector(15 downto 0);
    gap_mask   : std_logic_vector(15 downto 0);
    p_notch    : unsigned(2 downto 0);
    b_notch    : unsigned(3 downto 0);
    eb_armed   : std_logic;
    eb_dump    : std_logic;
    power_cut  : std_logic;
    overspeed  : std_logic;
    ats        : std_logic;
    aspect     : aspect_t;
    limit_bcd  : unsigned(11 downto 0);                    -- R140: 120
    time_bcd   : unsigned(15 downto 0);
    time_late  : std_logic;
    score_bcd  : unsigned(23 downto 0);
    banner     : banner_t;
    wipe       : unsigned(9 downto 0);
    rank       : unsigned(2 downto 0);
    fx_flash   : std_logic;
    fx_shake   : std_logic;
  end record;

  type snd_t is record                       -- levels are held; events last one frame
    horn       : std_logic;
    emg_hiss   : std_logic;
    overspeed  : std_logic;
    power_cut  : std_logic;
    gap_blip   : std_logic;
    ok_chirp   : std_logic;
    jingle     : jingle_t;
    jingle_go  : std_logic;
  end record;

  constant VIEW_ZERO : view_t := (
    mode => M_CALIB, frame_ctr => (others => '0'), pos_mm => (others => '0'),
    leg => '0', speed_bcd => (others => '0'), dist_bcd => (others => '0'),
    err_bcd => (others => '0'), err_over => '0', dock => '0',
    sw => (others => '0'), gap_mask => (others => '0'),
    p_notch => (others => '0'), b_notch => (others => '0'),
    eb_armed => '0', eb_dump => '0', power_cut => '0', overspeed => '0', ats => '0',
    aspect => A_GREEN, limit_bcd => (others => '0'), time_bcd => (others => '0'),
    time_late => '0', score_bcd => (others => '0'), banner => BN_NONE,
    wipe => (others => '0'), rank => (others => '0'), fx_flash => '0', fx_shake => '0');

  constant SND_ZERO : snd_t := (
    horn => '0', emg_hiss => '0', overspeed => '0', power_cut => '0',
    gap_blip => '0', ok_chirp => '0', jingle => J_NONE, jingle_go => '0');

  constant VIEW_FIELDS     : natural := 28;  -- fields in view_t
  constant VIEW_FIELD_BITS : natural := 24;  -- widest field (pos_mm, score_bcd)
  subtype view_field_t is unsigned(VIEW_FIELD_BITS - 1 downto 0);

  -- Field `id` of `v`, zero-extended to 24 bits; enums give their position.
  -- A mux: in hardware `id` is a small counter or a constant.
  function view_field(v : view_t; id : natural) return view_field_t;

end package;

package body densha_pkg is

  function sl(b : std_logic) return view_field_t is
  begin
    if b = '1' then
      return to_unsigned(1, VIEW_FIELD_BITS);
    end if;
    return to_unsigned(0, VIEW_FIELD_BITS);
  end function;

  function view_field(v : view_t; id : natural) return view_field_t is
  begin
    case id is
      when 0  => return to_unsigned(mode_t'pos(v.mode), VIEW_FIELD_BITS);
      when 1  => return resize(v.frame_ctr, VIEW_FIELD_BITS);
      when 2  => return v.pos_mm;
      when 3  => return sl(v.leg);
      when 4  => return resize(v.speed_bcd, VIEW_FIELD_BITS);
      when 5  => return resize(v.dist_bcd, VIEW_FIELD_BITS);
      when 6  => return resize(v.err_bcd, VIEW_FIELD_BITS);
      when 7  => return sl(v.err_over);
      when 8  => return sl(v.dock);
      when 9  => return resize(unsigned(v.sw), VIEW_FIELD_BITS);
      when 10 => return resize(unsigned(v.gap_mask), VIEW_FIELD_BITS);
      when 11 => return resize(v.p_notch, VIEW_FIELD_BITS);
      when 12 => return resize(v.b_notch, VIEW_FIELD_BITS);
      when 13 => return sl(v.eb_armed);
      when 14 => return sl(v.eb_dump);
      when 15 => return sl(v.power_cut);
      when 16 => return sl(v.overspeed);
      when 17 => return sl(v.ats);
      when 18 => return to_unsigned(aspect_t'pos(v.aspect), VIEW_FIELD_BITS);
      when 19 => return resize(v.limit_bcd, VIEW_FIELD_BITS);
      when 20 => return resize(v.time_bcd, VIEW_FIELD_BITS);
      when 21 => return sl(v.time_late);
      when 22 => return v.score_bcd;
      when 23 => return to_unsigned(banner_t'pos(v.banner), VIEW_FIELD_BITS);
      when 24 => return resize(v.wipe, VIEW_FIELD_BITS);
      when 25 => return resize(v.rank, VIEW_FIELD_BITS);
      when 26 => return sl(v.fx_flash);
      when 27 => return sl(v.fx_shake);
      when others => return to_unsigned(0, VIEW_FIELD_BITS);
    end case;
  end function;

end package body;
