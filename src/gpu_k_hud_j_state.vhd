-- gpu_hud_state: the HUD's state, stepped once a frame (design section 22.3; the
-- twin's hud2.step).
--
-- Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: none.
--
-- Equals hud2.step.
--
-- Boundary: step (one cycle, at the frame setup, with that frame's view on vw) in;
-- st out, registered: the state the frame is drawn with (hud2.step(st, view)),
-- valid the cycle after step. Board reset only: the state carries across a stop.
--   m, nd   two cascaded followers in 1/16 HUD angle units: each moves 1/8 of the
--           way to its target a frame (an arithmetic shift), at least 1 while apart;
--           m's target is the speed (bcd3 by shifts and adds, pinned at PEG_KMH) x 24
--           (x 16 + x 8) << 4, or the peg during READY... GO!'s self-test sweep
--   ban, bt the banner on screen and its age in frames (a new banner restarts it;
--           it saturates at BT_MAX); lt of the twin is always 0 and is not kept
--   rt      frames in M_RESULT, saturating; 0 in every other mode

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.gpu_hud_pkg.all;
use work.gpu_hud_const_pkg.all;

entity gpu_hud_state is
  port (
    clk  : in  std_logic;
    rst  : in  std_logic;
    step : in  std_logic;
    vw   : in  view_t;
    st   : out hud_state_t
  );
end entity;

architecture rtl of gpu_hud_state is
  signal s : hud_state_t := HUD_RESET;

  function bcd3(v : unsigned(11 downto 0)) return unsigned is
    variable h, t, o : unsigned(10 downto 0);
  begin
    h := resize(v(11 downto 8), 11);
    t := resize(v(7 downto 4), 11);
    o := resize(v(3 downto 0), 11);
    return shift_left(h, 6) + shift_left(h, 5) + shift_left(h, 2) + shift_left(t, 3) + shift_left(t, 1) + o;
  end function;

  -- hud2._follow: x + (target - x) >> NEEDLE_K, at least one unit while apart
  function follow(x, target : unsigned(15 downto 0)) return unsigned is
    variable d, stp : signed(17 downto 0);
  begin
    d := signed(resize(target, 18)) - signed(resize(x, 18));
    stp := shift_right(d, G2_NEEDLE_K);
    if stp = 0 and d > 0 then
      stp := to_signed(1, 18);
    elsif stp = 0 and d < 0 then
      stp := to_signed(-1, 18);
    end if;
    return resize(unsigned(signed(resize(x, 18)) + stp), 16);
  end function;
begin
  assert G2_FINE_BITS = 16 report "gpu_hud_state: follower width" severity failure;

  process (clk)
    variable k : unsigned(10 downto 0);
    variable tgt : unsigned(15 downto 0);
    variable m : unsigned(15 downto 0);
    variable want : unsigned(3 downto 0);
  begin
    if rising_edge(clk) then
      if step = '1' then
        if s.ban = to_unsigned(banner_t'pos(BN_READY_GO), 4) and s.bt >= G2_SWEEP0 and s.bt < G2_SWEEP1 then
          k := to_unsigned(G2_PEG_KMH, 11);
        else
          k := bcd3(vw.speed_bcd);
          if k > G2_PEG_KMH then k := to_unsigned(G2_PEG_KMH, 11); end if;
        end if;
        -- (k x 24) << FINE = k << 8 + k << 7
        tgt := resize(shift_left(resize(k, 16), 8) + shift_left(resize(k, 16), 7), 16);
        m := follow(s.m, tgt);
        s.m <= m;
        s.nd <= follow(s.nd, m);
        want := to_unsigned(banner_t'pos(vw.banner), 4);
        if want /= s.ban then
          s.ban <= want;
          s.bt <= (others => '0');
        elsif s.ban /= 0 and s.bt /= G2_BT_MAX then
          s.bt <= s.bt + 1;
        end if;
        if vw.mode = M_RESULT then
          if s.rt /= G2_BT_MAX then s.rt <= s.rt + 1; end if;
        else
          s.rt <= (others => '0');
        end if;
      end if;
      if rst = '1' then
        s <= HUD_RESET;
      end if;
    end if;
  end process;
  st <= s;
end architecture;
