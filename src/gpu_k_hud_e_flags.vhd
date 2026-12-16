-- gpu_hud_flags: the frame's flag vector, registers and BCD fields for the HUD's
-- screen program (design section 22.6; the twin's hudprog.flags, hud2._derived,
-- hud2.stamp_phase, hud2.pop_on).
--
-- Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: none.
--
-- Equals hudprog.flags (through hudpack.flag_vector), its registers and BCD fields.
--
-- Boundary: the view and the HUD state in; fl (the flag vector in the layout of
-- gpu_hud_const_pkg's FL_ constants, which the generator takes from hudpack.FLAGS),
-- the registers and the BCD fields out, registered: valid one cycle after the
-- inputs. Every field is set from the view, the state and the generated constants;
-- a field the program reads and this unit does not set stays 0 and the frame tables
-- differ from hudseq's in tests/vhdl/test_vhdl_hud_lines.py.
-- Arithmetic: bcd3 by shifts and adds (x 100 = x 64 + x 32 + x 4), the start bar's
-- rt x 471 by shifts and adds; no multiplier, no divide.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.gpu_hud_pkg.all;
use work.gpu_hud_const_pkg.all;

entity gpu_hud_flags is
  port (
    clk      : in  std_logic;
    vw       : in  view_t;
    st       : in  hud_state_t;
    sight_en : in  std_logic;                     -- '0': the stop sight is not drawn
    fl       : out std_logic_vector(FL_BITS - 1 downto 0);
    regs     : out hud_regs_t;
    bcd      : out hud_bcd_t
  );
end entity;

architecture rtl of gpu_hud_flags is

  function bcd3(v : unsigned(11 downto 0)) return natural is
    variable h, t, o : natural;
  begin
    h := to_integer(v(11 downto 8));
    t := to_integer(v(7 downto 4));
    o := to_integer(v(3 downto 0));
    return h * 64 + h * 32 + h * 4 + t * 8 + t * 2 + o;     -- shifts and adds
  end function;

  function b(c : boolean) return natural is
  begin
    if c then return 1; end if;
    return 0;
  end function;

  function sl(x : std_logic) return natural is
  begin
    if x = '1' then return 1; end if;
    return 0;
  end function;

begin

  process (clk)
    variable f : std_logic_vector(FL_BITS - 1 downto 0);
    variable blink, thr_ok, brk_ok, all_ok, kmh, lim, half_w, lo, hi, hh, w, rt, bt, ban, arrived, pdue : natural;
    variable y : integer;
    variable shown : boolean;

    procedure put(lo_bit, width, v : natural) is
    begin
      f(lo_bit + width - 1 downto lo_bit) := std_logic_vector(to_unsigned(v, width));
    end procedure;

  begin
    if rising_edge(clk) then
      f := (others => '0');
      blink := sl(vw.frame_ctr(HUD_BLINK_BIT));
      thr_ok := b(vw.sw(15 downto 10) = "000000");
      brk_ok := b(vw.sw(9 downto 0) = "1111111110");     -- R138: SW0 rests down
      all_ok := thr_ok * brk_ok;
      kmh := bcd3(vw.speed_bcd);
      lim := bcd3(vw.limit_bcd);
      rt := to_integer(st.rt);
      bt := to_integer(st.bt);
      ban := to_integer(st.ban);

      -- view fields
      put(FL_ASPECT, FLW_ASPECT, aspect_t'pos(vw.aspect));
      put(FL_DOCK, 1, sl(vw.dock));
      put(FL_ERR_OVER, 1, sl(vw.err_over));
      put(FL_LEG, 1, sl(vw.leg));
      put(FL_OVERSPEED, 1, sl(vw.overspeed));
      put(FL_TIME_LATE, 1, sl(vw.time_late));
      put(FL_SW0, 1, sl(vw.sw(0)));   put(FL_SW1, 1, sl(vw.sw(1)));
      put(FL_SW2, 1, sl(vw.sw(2)));   put(FL_SW3, 1, sl(vw.sw(3)));
      put(FL_SW4, 1, sl(vw.sw(4)));   put(FL_SW5, 1, sl(vw.sw(5)));
      put(FL_SW6, 1, sl(vw.sw(6)));   put(FL_SW7, 1, sl(vw.sw(7)));
      put(FL_SW8, 1, sl(vw.sw(8)));   put(FL_SW9, 1, sl(vw.sw(9)));
      put(FL_SW10, 1, sl(vw.sw(10))); put(FL_SW11, 1, sl(vw.sw(11)));
      put(FL_SW12, 1, sl(vw.sw(12))); put(FL_SW13, 1, sl(vw.sw(13)));
      put(FL_SW14, 1, sl(vw.sw(14))); put(FL_SW15, 1, sl(vw.sw(15)));

      -- hud2._derived
      put(FL_THR_OK, 1, thr_ok);
      put(FL_BRK_OK, 1, brk_ok);
      put(FL_ALL_OK, 1, all_ok);
      put(FL_NOT_OK, 1, 1 - all_ok);
      put(FL_START_OK, 1, b(rt >= HUD_RESULT_HOLD));
      put(FL_START_WAIT, 1, b(rt < HUD_RESULT_HOLD));
      arrived := b(vw.mode = M_SCORE or (vw.mode = M_RESULT and vw.banner /= BN_TIME_OVER));
      -- R152: before the leg's pass point the line reads PASS and the passing station
      if (vw.mode = M_DEPART or vw.mode = M_RUN) and
         ((vw.leg = '0' and vw.pos_mm < to_unsigned(PASS_AT(0), 24)) or
          (vw.leg = '1' and vw.pos_mm < to_unsigned(PASS_AT(1), 24))) then
        pdue := 1;
      else
        pdue := 0;
      end if;
      if pdue = 1 then
        put(FL_NEXTW, 2, 2);
      else
        put(FL_NEXTW, 2, arrived);
      end if;
      put(FL_STN, 2, sl(vw.leg) + 2 * pdue);

      -- hudprog.flags: the frame's bits
      put(FL_BLINK, 1, blink);
      put(FL_CALIB, 1, b(vw.mode = M_CALIB));
      put(FL_SIGHT, 1, b((vw.mode = M_APPROACH or vw.mode = M_SCORE) and sight_en = '1'));
      put(FL_CARD, 1, b(vw.mode = M_DEPART and to_integer(vw.wipe) < 2 * HUD_WIPE_CENTRE));
      put(FL_RESULT, 1, b(vw.mode = M_RESULT));
      put(FL_FIG120, 1, b(lim > 0 and lim < HUD_FULL_KMH));
      put(FL_FIG_HOT20, 1, b(lim > 0 and lim < 20));
      put(FL_FIG_HOT40, 1, b(lim > 0 and lim < 40));
      put(FL_FIG_HOT60, 1, b(lim > 0 and lim < 60));
      put(FL_FIG_HOT80, 1, b(lim > 0 and lim < 80));
      put(FL_FIG_HOT100, 1, b(lim > 0 and lim < 100));
      put(FL_B_HOT, 1, b(vw.b_notch >= 7));
      put(FL_EB_ON, 1, sl(vw.eb_dump) * blink);
      put(FL_CALIB_MSG, 1, 1 - all_ok * b(ban = banner_t'pos(BN_CONTROLLER_READY)));
      put(FL_P_GT0, 1, b(vw.p_notch > 0)); put(FL_P_GT1, 1, b(vw.p_notch > 1));
      put(FL_P_GT2, 1, b(vw.p_notch > 2)); put(FL_P_GT3, 1, b(vw.p_notch > 3));
      put(FL_P_GT4, 1, b(vw.p_notch > 4)); put(FL_P_GT5, 1, b(vw.p_notch > 5));
      put(FL_B_GT0, 1, b(vw.b_notch > 0)); put(FL_B_GT1, 1, b(vw.b_notch > 1));
      put(FL_B_GT2, 1, b(vw.b_notch > 2)); put(FL_B_GT3, 1, b(vw.b_notch > 3));
      put(FL_B_GT4, 1, b(vw.b_notch > 4)); put(FL_B_GT5, 1, b(vw.b_notch > 5));
      put(FL_B_GT6, 1, b(vw.b_notch > 6)); put(FL_B_GT7, 1, b(vw.b_notch > 7));
      -- the pilot lamps: lit while their flag is set, on the blink phase if they blink
      put(FL_LAMP_POWER_CUT, 1, sl(vw.power_cut) * b(blink = 1 or HUD_LAMP_BL_POWER_CUT = 0));
      put(FL_LAMP_GAP_P, 1, b(vw.gap_mask(15 downto 10) /= "000000") * b(blink = 1 or HUD_LAMP_BL_GAP_P = 0));
      put(FL_LAMP_GAP_B, 1, b(vw.gap_mask(9 downto 2) /= "00000000") * b(blink = 1 or HUD_LAMP_BL_GAP_B = 0));
      put(FL_LAMP_ATS, 1, sl(vw.ats) * b(blink = 1 or HUD_LAMP_BL_ATS = 0));
      put(FL_LAMP_OVERSPEED, 1, sl(vw.overspeed) * b(blink = 1 or HUD_LAMP_BL_OVERSPEED = 0));
      put(FL_LAMP_EB_ARMED, 1, sl(vw.eb_armed) * b(blink = 1 or HUD_LAMP_BL_EB_ARMED = 0));

      -- the registers: the doors, the result panel, the start bar
      half_w := to_integer(vw.wipe(9 downto 1));
      lo := HUD_WIPE_CENTRE - half_w;
      hi := HUD_WIPE_CENTRE + half_w;
      if rt < 7 then hh := HUD_PANEL_OPEN(rt); else hh := HUD_PANEL_OPEN(7); end if;
      if hh > HUD_PANEL_FULL then hh := HUD_PANEL_FULL; end if;
      -- rt x 471 >> 8: 471 = 256 + 128 + 64 + 16 + 4 + 2 + 1
      w := to_integer(shift_right(to_unsigned(rt * 256 + rt * 128 + rt * 64 + rt * 16 + rt * 4 + rt * 2 + rt, 17), 8));
      put(FL_PANEL_OPEN, 1, b(hh >= 4));
      put(FL_PANEL_FULL, 1, b(hh >= HUD_PANEL_FULL));
      put(FL_BAR_FILL, 1, b(rt < HUD_RESULT_HOLD and w > 0));
      y := lo - HUD_DOOR_SEAM + 4;
      put(FL_RULE_TOP, 1, b(HUD_DOOR_TOP <= y and y < HUD_DOOR_BOT and (y < lo - 4 or y >= hi + 4)));
      y := hi + HUD_DOOR_SEAM - 6;
      put(FL_RULE_BOT, 1, b(HUD_DOOR_TOP <= y and y < HUD_DOOR_BOT and (y < lo - 4 or y >= hi + 4)));

      -- the banner (hud2.stamp_phase with no hold and no blinking stamp; hud2.pop_on)
      shown := ban /= 0;
      if (ban = banner_t'pos(BN_BRAKE_ZONE) or ban = banner_t'pos(BN_STATION_AHEAD)) and   -- POP_BANNERS
         not (bt < HUD_POP_FRAMES and to_integer(vw.dist_bcd) >= HUD_POP_MIN_BCD) then
        shown := false;
      end if;
      put(FL_BAN, FLW_BAN, ban);
      put(FL_SHOWN, 1, b(shown));
      put(FL_SLAM, 1, b(ban /= 0 and bt < HUD_STAMP_SLAM));
      put(FL_FLASH, 1, b(ban /= 0 and bt = HUD_STAMP_FLASH));
      put(FL_SUB_ON, 1, b(bt > HUD_STAMP_FLASH));
      put(FL_NOB, 1, b(ban = banner_t'pos(BN_BRAKE_ZONE) and vw.mode = M_APPROACH and kmh = 0
                       and vw.b_notch = 0 and blink = 1));
      -- the rank letter
      if rt < 10 then
        put(FL_RANK_ON, 1, b(vw.mode = M_RESULT and HUD_RANK_SCALE(rt) /= 0));
      else
        put(FL_RANK_ON, 1, b(vw.mode = M_RESULT and HUD_RANK_SCALE(10) /= 0));
      end if;
      put(FL_RANK_FLASH, 1, b(rt = HUD_RANK_FLASH));
      if vw.rank < 5 then put(FL_RANK_N, FLW_RANK_N, to_integer(vw.rank));
      else put(FL_RANK_N, FLW_RANK_N, 4); end if;

      fl <= f;
      regs(0) <= (others => '0');
      regs(1) <= to_signed(lo, 12);
      regs(2) <= to_signed(hi, 12);
      regs(3) <= to_signed(hh, 12);
      regs(4) <= to_signed(w, 12);
      bcd(0) <= resize(vw.time_bcd, 24);
      bcd(1) <= vw.score_bcd;
      bcd(2) <= resize(vw.dist_bcd, 24);
      bcd(3) <= resize(vw.speed_bcd, 24);
      bcd(4) <= resize(vw.err_bcd, 24);
      bcd(5) <= resize(vw.b_notch, 24);
      bcd(6) <= resize(vw.limit_bcd, 24);
      bcd(7) <= resize(vw.p_notch, 24);
    end if;
  end process;

end architecture;
