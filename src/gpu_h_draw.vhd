-- gpu_draw: one instance at a time through the vertex stage, the triangle fetch, the
-- near clip, setup, the rasteriser and the pixel pipeline (architecture §7b; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals engine.draw_instances for one instance (the body of its loop over instances):
-- every triangle record in order, skipped, clipped into one or two triangles, set up
-- (or culled) and rasterised into the buffer. Boundary: the buffer writes (fw_*), and
-- the phase counters, which equal engine.phases' instances, vertices, skip, clip,
-- setup, spans, pixels and drain for the instances drawn since cnt_clr.
--
-- The phases run one at a time and back to back, as the twin charges them: each
-- unit's done is high in its last cycle, and in that cycle this sequencer decides
-- the next phase and registers its start, so the next unit's first cycle is the
-- cycle after. Taking a record pops it from gpu_trifetch's queue; a skipped record
-- is the one cycle it is charged. inst_done is high in the instance's last cycle;
-- the next inst_start may come in the cycle after it.
-- The vertex cache (320 entries x 150 bits) and its flag array are distributed RAM:
-- one write port, three asynchronous read ports each (RAM64M in the fabric).
-- Phase counters: one per engine.phases entry, each counting the cycles the twin
-- charges to it (asserted equal by tests/vhdl/test_vhdl_gpu_draw.py).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_draw is
  generic (G_FLAT : boolean := false);
  port (
    clk        : in  std_logic;
    rst        : in  std_logic := '0';     -- one reset for every block (arch. §1 rule 2)
    inst_start : in  std_logic;
    inst       : in  inst_t;
    inst_done  : out std_logic;
    dither     : in  unsigned(1 downto 0);
    cnt_clr    : in  std_logic;
    counts     : out phcnts_t;
    -- the depth read and buffer write (gpu_fb)
    dr_en      : out std_logic;
    dr_addr    : out faddr_t;
    dr_data    : in  depth_t;
    fw_en      : out std_logic;
    fw_addr    : out faddr_t;
    fw_colour  : out c12_t;
    fw_depth   : out depth_t;
    -- trace of setup (test benches)
    su_done, su_rjct, su_norows : out std_logic;
    su_rec     : out rrec_t;
    su_pc      : out pconst_t
  );
end entity;

architecture rtl of gpu_draw is
  type st_t is (S_IDLE, S_VTX, S_SKIP, S_CLIP, S_SETUP, S_RAST);
  signal st : st_t := S_IDLE;
  -- vertex cache and flags
  type cache_t is array (0 to G_VCACHE_ENTRIES - 1) of vtxw_t;
  signal cache : cache_t := (others => (others => '0'));
  type flags_t is array (0 to G_VCACHE_ENTRIES - 1) of std_logic_vector(1 downto 0);
  signal fla : flags_t := (others => "00");
  attribute ram_style : string;
  attribute ram_style of cache : signal is "distributed";
  attribute ram_style of fla : signal is "distributed";
  signal c_we, f_we, f_ok, f_front : std_logic;
  signal c_wa, f_wa : unsigned(8 downto 0);
  signal c_wd : vtx_t;
  signal fa0, fa1, fa2 : unsigned(8 downto 0) := (others => '0');
  signal fd0, fd1, fd2 : std_logic_vector(1 downto 0);
  -- units
  signal v_start : std_logic;
  signal v_done, v_ib, v_vb, fetch_go : std_logic := '0';
  signal ins : inst_t := INST_ZERO;
  signal head : tri_t;
  signal head_v, last_v, pop : std_logic;
  signal cur : tri_t := TRI_ZERO;
  signal remn : natural range 0 to 255 := 0;
  signal cv : vtx3_t;
  signal c_start, c_done, c_n4 : std_logic := '0';
  signal c_pv : vtx4_t;
  signal s_start, s_done, s_rjct, s_norows, s_load : std_logic := '0';
  signal s_vin : vtx3_t := (others => VTX_ZERO);
  signal s_rec : rrec_t;
  signal s_pc : pconst_t;
  signal second : std_logic := '0';          -- the clip polygon's second triangle is due
  signal from_clip : std_logic := '0';
  signal r_start, r_done, r_row, r_pix, r_drain : std_logic := '0';
  signal px_v : std_logic;
  signal px_x : unsigned(8 downto 0);
  signal px_y : row_t;
  signal px_acc : acc3_t;
  signal p_ready : std_logic;
  signal cnt : phcnts_t := (others => 0);
  signal phase_end, more : std_logic;
begin
  -- ---------------------------------------------------------------- memories
  process (clk)
  begin
    if rising_edge(clk) then
      if c_we = '1' then cache(to_integer(c_wa)) <= vtx_pack(c_wd); end if;
      if f_we = '1' then fla(to_integer(f_wa)) <= f_ok & f_front; end if;
    end if;
  end process;
  fd0 <= fla(to_integer(fa0)); fd1 <= fla(to_integer(fa1)); fd2 <= fla(to_integer(fa2));
  cv(0) <= vtx_unpack(cache(to_integer(cur.idx(26 downto 18))));
  cv(1) <= vtx_unpack(cache(to_integer(cur.idx(17 downto 9))));
  cv(2) <= vtx_unpack(cache(to_integer(cur.idx(8 downto 0))));

  -- ---------------------------------------------------------------- units
  u_v : entity work.gpu_vertex generic map (G_FLAT => G_FLAT)
    port map (clk => clk, rst => rst, start => v_start, inst => inst, inst_busy => v_ib, vert_busy => v_vb,
              done => v_done, fetch_go => fetch_go, c_we => c_we, c_wa => c_wa, c_wd => c_wd,
              f_we => f_we, f_wa => f_wa, f_ok => f_ok, f_front => f_front);
  u_f : entity work.gpu_trifetch generic map (G_FLAT => G_FLAT)
    port map (clk => clk, go => fetch_go, model => ins.model, mirror => ins.mirror, tone => ins.tone,
              fa0 => fa0, fa1 => fa1, fa2 => fa2, fd0 => fd0, fd1 => fd1, fd2 => fd2,
              head => head, head_v => head_v, pop => pop, last_v => last_v);
  u_c : entity work.gpu_clip
    port map (clk => clk, start => c_start, vin => cv, done => c_done, pv => c_pv, n4 => c_n4);
  u_s : entity work.gpu_setup
    port map (clk => clk, start => s_start, vin => s_vin, tex => cur.tex, shade => cur.shade,
              flags => cur.flags, done => s_done, rjct => s_rjct, norows => s_norows,
              rec => s_rec, pc => s_pc, p_load => s_load);
  u_r : entity work.gpu_raster
    port map (clk => clk, rst => rst, start => r_start, rec => s_rec, done => r_done, ph_row => r_row,
              ph_pix => r_pix, ph_drain => r_drain, px_v => px_v, px_x => px_x, px_y => px_y,
              px_acc => px_acc);
  u_p : entity work.gpu_pixel generic map (G_FLAT => G_FLAT)
    port map (clk => clk, rst => rst, load => s_load, pc_in => s_pc, ready => p_ready, dither => dither,
              px_v => px_v, px_x => px_x, px_y => px_y, px_acc => px_acc,
              dr_en => dr_en, dr_addr => dr_addr, dr_data => dr_data,
              fw_en => fw_en, fw_addr => fw_addr, fw_colour => fw_colour, fw_depth => fw_depth);

  -- setup's vertices: the cache, or the clip polygon's fan (0, 1, 2), (0, 2, 3)
  s_vin <= cv when from_clip = '0' else
           (c_pv(0), c_pv(1), c_pv(2)) when second = '0' else
           (c_pv(0), c_pv(2), c_pv(3));

  -- the last cycle of a phase after which the sequencer takes the next record
  phase_end <= '1' when (st = S_VTX and v_done = '1') or st = S_SKIP or
                        (st = S_SETUP and s_done = '1' and (s_rjct = '1' or s_norows = '1')) or
                        (st = S_RAST and r_done = '1') else '0';
  more <= '1' when (from_clip = '1' and c_n4 = '1' and second = '0') or remn > 0 else '0';
  inst_done <= phase_end and not more;
  pop <= '1' when phase_end = '1' and not (from_clip = '1' and c_n4 = '1' and second = '0')
                 and remn > 0 else '0';
  -- the vertex unit's start cycle is the instance's first
  v_start <= inst_start when st = S_IDLE else '0';

  counts <= cnt;
  su_done <= s_done; su_rjct <= s_rjct; su_norows <= s_norows; su_rec <= s_rec; su_pc <= s_pc;

  process (clk)
    variable h : tri_t;
  begin
    if rising_edge(clk) then
      c_start <= '0'; s_start <= '0'; r_start <= '0';
      -- the phase counters
      if cnt_clr = '1' then
        cnt <= (others => 0);
      else
        if v_ib = '1' then cnt(PH_INST) <= cnt(PH_INST) + 1; end if;
        if v_vb = '1' then cnt(PH_VERT) <= cnt(PH_VERT) + 1; end if;
        if st = S_SKIP then cnt(PH_SKIP) <= cnt(PH_SKIP) + 1; end if;
        if st = S_CLIP then cnt(PH_CLIP) <= cnt(PH_CLIP) + 1; end if;
        if st = S_SETUP then cnt(PH_SETUP) <= cnt(PH_SETUP) + 1; end if;
        if r_row = '1' then cnt(PH_SPAN) <= cnt(PH_SPAN) + 1; end if;
        if r_pix = '1' then cnt(PH_PIX) <= cnt(PH_PIX) + 1; end if;
        if r_drain = '1' then cnt(PH_DRAIN) <= cnt(PH_DRAIN) + 1; end if;
      end if;

      case st is
        when S_IDLE =>
          if inst_start = '1' then
            ins <= inst;
            remn <= G_MREC_NT(to_integer(inst.model));
            st <= S_VTX;
          end if;
        when S_CLIP =>
          if c_done = '1' then
            from_clip <= '1'; second <= '0';
            s_start <= '1';
            st <= S_SETUP;
          end if;
        when S_SETUP =>
          if s_done = '1' and s_rjct = '0' and s_norows = '0' then
            r_start <= '1';
            st <= S_RAST;
          end if;
        when others =>
          null;
      end case;

      if phase_end = '1' then
        if from_clip = '1' and c_n4 = '1' and second = '0' then
          second <= '1';
          s_start <= '1';
          st <= S_SETUP;
        elsif remn > 0 then
          h := head;
          assert head_v = '1' report "gpu_draw: no classified record when one is due" severity failure;
          cur <= h;
          remn <= remn - 1;
          from_clip <= '0'; second <= '0';
          if h.skip = '1' then
            st <= S_SKIP;
          elsif h.clip = '1' then
            c_start <= '1';
            st <= S_CLIP;
          else
            s_start <= '1';
            st <= S_SETUP;
          end if;
        else
          from_clip <= '0'; second <= '0';
          st <= S_IDLE;
        end if;
      end if;
      -- reset (ruling R71: one reset for every block): back to idle, nothing of the
      -- old job runs on
      if rst = '1' then
        st <= S_IDLE;
        from_clip <= '0'; second <= '0'; remn <= 0;
        c_start <= '0'; s_start <= '0'; r_start <= '0';
      end if;
    end if;
  end process;
end architecture;
