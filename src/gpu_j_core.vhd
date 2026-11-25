-- gpu_core: the drawing side of the 3D view: the engine's jobs, the frame sequencing
-- and the two frame buffers (architecture §7b; ruling R59). The synthesis top of
-- milestone M4; gpu_video (M5) adds scan-out, the sky and the HUD face around it.
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals engine.run_frames' buffer side (FramePair: draw into the back buffer, swap
-- at the first tick after the job finishes, the heading latched with the picture).
-- Boundary: the front buffer as scan-out reads it (sr_*), front_valid, and the front
-- picture's heading.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_core is
  generic (
    G_FLAT  : boolean := false;
    G_LIMIT : natural := G_MAX_SETUP_TRIS;     -- test only
    G_STALL : natural := 0                     -- test only
  );
  port (
    clk         : in  std_logic;
    rst         : in  std_logic;
    tick        : in  std_logic;               -- the frame's first cycle
    pos         : in  unsigned(23 downto 0);   -- the current view's pos_mm
    dither      : in  unsigned(1 downto 0);
    sr_en       : in  std_logic;
    sr_addr     : in  faddr_t;
    sr_data     : out c12_t;                   -- 3 cycles after sr_addr
    front_valid : out std_logic;
    swap_out    : out std_logic;               -- the buffers swap this cycle
    heading     : out yaw_t;                   -- the front picture's camera heading
    counts      : out ecnts_t                  -- the last finished job's
  );
end entity;

architecture rtl of gpu_core is
  signal job_start, job_done, busy, swap : std_logic;
  signal clear_start, clear_done, front : std_logic;
  signal dr_en, fw_en : std_logic;
  signal dr_addr, fw_addr : faddr_t;
  signal dr_data, fw_depth : depth_t;
  signal fw_colour : c12_t;
  signal e_heading : yaw_t;
  signal hd_back, hd_front : yaw_t := (others => '0');
  signal e_counts, last_counts : ecnts_t := (others => 0);
  signal jd_d : std_logic := '0';
begin
  u_seq : entity work.gpu_frameseq
    port map (clk => clk, rst => rst, tick => tick, job_done => job_done, busy => busy,
              job_start => job_start, swap => swap);
  u_eng : entity work.gpu_engine generic map (G_FLAT => G_FLAT, G_LIMIT => G_LIMIT, G_STALL => G_STALL)
    port map (clk => clk, rst => rst, job_start => job_start, pos => pos, dither => dither,
              job_done => job_done, busy => busy, heading => e_heading, counts => e_counts,
              clear_start => clear_start, clear_done => clear_done,
              dr_en => dr_en, dr_addr => dr_addr, dr_data => dr_data,
              fw_en => fw_en, fw_addr => fw_addr, fw_colour => fw_colour, fw_depth => fw_depth);
  u_fb : entity work.gpu_fb generic map (G_FLAT => G_FLAT)
    port map (clk => clk, rst => rst, clear_start => clear_start, clear_done => clear_done,
              swap => swap, front => front, front_valid => front_valid,
              pw_en => fw_en, pw_addr => fw_addr, pw_colour => fw_colour, pw_depth => fw_depth,
              dr_en => dr_en, dr_addr => dr_addr, dr_data => dr_data,
              sr_en => sr_en, sr_addr => sr_addr, sr_data => sr_data);

  swap_out <= swap;
  heading <= hd_front;
  counts <= last_counts;

  process (clk)
  begin
    if rising_edge(clk) then
      if job_done = '1' then
        hd_back <= e_heading;
      end if;
      jd_d <= job_done;
      if jd_d = '1' then
        last_counts <= e_counts;                 -- the job's last cycle counted by now
      end if;
      if rst = '1' then
        hd_front <= (others => '0');
      elsif swap = '1' then
        hd_front <= hd_back;
      end if;
    end if;
  end process;
end architecture;
