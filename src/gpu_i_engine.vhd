-- gpu_engine: the engine's job for one view: clear the back buffer, build the scene
-- (and drop), draw every list entry (architecture §7b; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals engine.FramePair.draw: b.clear(), scene.build(pos), draw_instances, the
-- heading latched with the picture; and engine.cycles: the job takes exactly the sum
-- of engine.phases (counted per phase in counts, E_TOTAL the job's cycles). Boundary:
-- the back buffer's writes (through gpu_fb's ports), heading (from the scene's end, so valid in job_done's
-- cycle), counts.
--
-- job_start is the job's first cycle (it is gpu_fb's clear_start). pos is latched
-- SCENE_PREP + 4 cycles before the clear's end, while gpu_scene's prep computes the
-- camera; the scene phase starts in the cycle after the clear's last, the draw in
-- the cycle after the scene's (or the drop's) last, and each next instance in the
-- cycle after the previous instance's last. job_done is high in the job's last
-- cycle. G_STALL (test only, shipped 0) adds that many idle cycles before the end:
-- a late job for the frame-sequencing tests.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_engine is
  generic (
    G_FLAT  : boolean := false;
    G_LIMIT : natural := G_MAX_SETUP_TRIS;     -- test only
    G_STALL : natural := 0;                    -- test only
    G_EMPTY : boolean := false;                -- test only: an empty list (off-path F3)
    G_HEAD_SLOW : natural := 0                 -- test only: the scene's head search slowed
  );
  port (
    clk         : in  std_logic;
    rst         : in  std_logic := '0';     -- one reset for every block (arch. §1 rule 2)
    job_start   : in  std_logic;
    pos         : in  unsigned(23 downto 0);
    dither      : in  unsigned(1 downto 0);
    job_done    : out std_logic;
    busy        : out std_logic;
    heading     : out yaw_t;                   -- the finished job's camera heading
    counts      : out ecnts_t;
    -- gpu_fb
    clear_start : out std_logic;
    clear_done  : in  std_logic;
    dr_en       : out std_logic;
    dr_addr     : out faddr_t;
    dr_data     : in  depth_t;
    fw_en       : out std_logic;
    fw_addr     : out faddr_t;
    fw_colour   : out c12_t;
    fw_depth    : out depth_t
  );
end entity;

architecture rtl of gpu_engine is
  type st_t is (S_IDLE, S_CLEAR, S_SCENE, S_DRAW, S_WAIT, S_STALL);
  signal st : st_t := S_IDLE;
  signal ccnt : natural range 0 to 2 ** 17 - 1 := 0;
  signal prep, sc_start, sc_done, ph_scene, ph_drop, head_v, fin, adv : std_logic := '0';
  signal head : lent_t;
  signal sc_heading, hd : yaw_t := (others => '0');
  signal inst_start : std_logic;
  signal inst_done, cnt_clr : std_logic := '0';
  signal dcnt : phcnts_t;
  signal cnt : ecnts_t := (others => 0);
  signal stall : natural range 0 to 2 ** 20 := 0;
  signal last, go : std_logic := '0';
  signal sc_empty : std_logic;
  constant PREP_AT : natural := G_BUF_PIXELS - SCENE_PREP - 4;   -- clear cycle of prep
begin
  assert PREP_AT > 0 report "gpu_engine: the clear is shorter than the scene prep" severity failure;

  u_s : entity work.gpu_scene generic map (G_FLAT => G_FLAT, G_LIMIT => G_LIMIT, G_EMPTY => G_EMPTY,
                                         G_HEAD_SLOW => G_HEAD_SLOW)
    port map (clk => clk, rst => rst, prep => prep, pos => pos, start => sc_start, ph_scene => ph_scene,
              ph_drop => ph_drop, done => sc_done, heading => sc_heading, head => head,
              head_v => head_v, fin => fin, empty => sc_empty, adv => adv);
  u_d : entity work.gpu_draw generic map (G_FLAT => G_FLAT)
    port map (clk => clk, rst => rst, inst_start => inst_start, inst => head.inst, inst_done => inst_done,
              dither => dither, cnt_clr => cnt_clr, counts => dcnt,
              dr_en => dr_en, dr_addr => dr_addr, dr_data => dr_data,
              fw_en => fw_en, fw_addr => fw_addr, fw_colour => fw_colour, fw_depth => fw_depth,
              su_done => open, su_rjct => open, su_norows => open, su_rec => open, su_pc => open);

  clear_start <= job_start when st = S_IDLE else '0';
  prep <= '1' when st = S_CLEAR and ccnt = PREP_AT else '0';
  inst_start <= go and head_v;
  adv <= inst_start;
  -- the job's last cycle: the last instance's, the scene's for an empty list, the stall's
  -- (an empty list ends in the scene's last cycle: every cycle of a job is a phase's,
  -- ruling R68 b)
  -- (S_WAIT: an instance ended before the scene's head search found the next entry or
  -- the list's end; ruling R71: the engine waits, the cycles charged to the drop phase
  -- as engine.head_wait charges them)
  last <= '1' when (st = S_DRAW and inst_done = '1' and head_v = '0' and fin = '1') or
                   (st = S_WAIT and head_v = '0' and fin = '1') or
                   (st = S_SCENE and sc_done = '1' and sc_empty = '1') or
                   (st = S_STALL and stall = 1) else '0';
  job_done <= last when G_STALL = 0 or st = S_STALL else '0';
  busy <= '0' when st = S_IDLE else '1';
  heading <= hd;
  process (dcnt, cnt)
  begin
    counts <= cnt;
    for i in 0 to 7 loop counts(E_DRAW + i) <= dcnt(i); end loop;
  end process;

  process (clk)
  begin
    if rising_edge(clk) then
      sc_start <= '0'; go <= '0'; cnt_clr <= '0';
      if st /= S_IDLE then cnt(E_TOTAL) <= cnt(E_TOTAL) + 1; end if;
      case st is
        when S_IDLE =>
          if job_start = '1' then
            st <= S_CLEAR; ccnt <= 2;
            cnt <= (others => 0);
            cnt(E_CLEAR) <= 1; cnt(E_TOTAL) <= 1;
            cnt_clr <= '1';
          end if;
        when S_CLEAR =>
          cnt(E_CLEAR) <= cnt(E_CLEAR) + 1;
          ccnt <= ccnt + 1;
          if clear_done = '1' then
            assert ccnt = G_BUF_PIXELS report "gpu_engine: the clear is not BUF_PIXELS cycles" severity failure;
            st <= S_SCENE; sc_start <= '1';
          end if;
        when S_SCENE =>
          if ph_scene = '1' then cnt(E_SCENE) <= cnt(E_SCENE) + 1; end if;
          if ph_drop = '1' then cnt(E_DROP) <= cnt(E_DROP) + 1; end if;
          if sc_start = '1' then
            hd <= sc_heading;                  -- the camera of the clear's prep: valid by job_done
          end if;
          if sc_done = '1' then
            if sc_empty = '1' then
              if G_STALL > 0 then st <= S_STALL; stall <= G_STALL; else st <= S_IDLE; end if;
            else
              st <= S_DRAW; go <= '1';
            end if;
          end if;
        when S_DRAW =>
          assert not (go = '1' and head_v = '0') report "gpu_engine: no entry at the draw's start"
            severity failure;
          if inst_done = '1' then
            if head_v = '1' then
              go <= '1';
            elsif fin = '1' then
              if G_STALL > 0 then st <= S_STALL; stall <= G_STALL; else st <= S_IDLE; end if;
            else
              st <= S_WAIT;
            end if;
          end if;
        when S_WAIT =>
          cnt(E_DROP) <= cnt(E_DROP) + 1;
          if head_v = '1' then
            st <= S_DRAW; go <= '1';
          elsif fin = '1' then
            if G_STALL > 0 then st <= S_STALL; stall <= G_STALL; else st <= S_IDLE; end if;
          end if;
        when S_STALL =>
          cnt(E_STALL) <= cnt(E_STALL) + 1;
          if stall = 1 then st <= S_IDLE; else stall <= stall - 1; end if;
      end case;
      -- reset (ruling R71: one reset for every block): back to idle, nothing of the
      -- old job runs on
      if rst = '1' then
        st <= S_IDLE;
        go <= '0'; sc_start <= '0';
      end if;
    end if;
  end process;
end architecture;
