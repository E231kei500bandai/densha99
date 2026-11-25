-- gpu_fb: the two colour buffers, the depth buffer, the clear and the swap
-- (architecture §7b, rulings R54 and R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals raster.Buffers and engine.FramePair: clear() (colour to KEY, depth to 0,
-- in COST.clear * BUF_PIXELS = 84,000 cycles, one word of each a cycle through its
-- own write port), the engine's writes to the back buffer, and swap(). Boundary: the
-- words the depth read port (dr) and the scan-out port (sr, the front buffer) return,
-- G_MEM_LAT = 3 cycles after the address.
--
-- clear_start is the first clear cycle (word 0 is written in it); clear_done is high
-- in the last (word 83,999), so the clear takes 84,000 cycles, both included. The
-- engine never writes pixels while clearing. swap flips front at once; scan-out
-- reads are muxed by the front select of three cycles before, so the word a read
-- returns comes from the buffer that was front when it was addressed.
-- front_valid is 0 after reset until the first swap (the sky shows: the twin's
-- initial key buffers).
-- Longest-path candidate (Stage 1b draft H2a, the 30 blocks of a buffer): a write's
-- address and data come from registers (the clear counter, gpu_pixel's S16) through
-- one 2:1 mux to the 30 blocks' write ports; reads leave each buffer through
-- gpu_mem_fb's registered lane-select mux.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_fb is
  generic (G_FLAT : boolean := false);
  port (
    clk         : in  std_logic;
    rst         : in  std_logic;
    clear_start : in  std_logic;
    clear_done  : out std_logic;
    swap        : in  std_logic;
    front       : out std_logic;
    front_valid : out std_logic;
    -- the pixel pipeline
    pw_en     : in  std_logic;
    pw_addr   : in  faddr_t;
    pw_colour : in  c12_t;
    pw_depth  : in  depth_t;
    dr_en     : in  std_logic;
    dr_addr   : in  faddr_t;
    dr_data   : out depth_t;
    -- scan-out (the front buffer)
    sr_en     : in  std_logic;
    sr_addr   : in  faddr_t;
    sr_data   : out c12_t
  );
end entity;

architecture rtl of gpu_fb is
  signal clearing : std_logic := '0';
  signal ccnt : faddr_t := (others => '0');
  signal fr : std_logic := '0';
  signal fv : std_logic := '0';
  signal fr_d : std_logic_vector(1 to 3) := (others => '0');
  signal we0, we1 : std_logic;
  signal rd0, rd1, rdd : std_logic_vector(11 downto 0);
  signal sre0, sre1 : std_logic;
  signal w_addr_c : faddr_t;
  signal w_col_c, w_dep_c : std_logic_vector(11 downto 0);
  signal w_en_c : std_logic;
  signal fr_w : std_logic;
begin
  assert G_BUF_PIXELS <= 2 ** 17 report "gpu_fb: address width" severity failure;

  -- the clear's word this cycle: 0 in the start cycle, then the counter
  w_en_c <= clear_start or clearing or pw_en;
  w_addr_c <= (others => '0') when clear_start = '1' else
              ccnt when clearing = '1' else pw_addr;
  w_col_c <= std_logic_vector(to_unsigned(G_KEY, 12)) when (clear_start or clearing) = '1' else
             std_logic_vector(pw_colour);
  w_dep_c <= (others => '0') when (clear_start or clearing) = '1' else std_logic_vector(pw_depth);
  clear_done <= '1' when clearing = '1' and ccnt = G_BUF_PIXELS - 1 else '0';

  process (clk)
  begin
    if rising_edge(clk) then
      if clear_start = '1' then
        clearing <= '1';
        ccnt <= to_unsigned(1, ccnt'length);
      elsif clearing = '1' then
        if ccnt = G_BUF_PIXELS - 1 then
          clearing <= '0';
        else
          ccnt <= ccnt + 1;
        end if;
      end if;
      if rst = '1' then
        clearing <= '0';                         -- ruling R71: the clear stops too
        fr <= '0';
        fv <= '0';
      elsif swap = '1' then
        fr <= not fr;
        fv <= '1';
      end if;
      fr_d <= fr & fr_d(1 to 2);
    end if;
  end process;

  -- a write goes to the back buffer and the depth buffer in the cycle it is given
  -- (the memories commit it at that cycle's edge); in a swap's cycle, to the buffer
  -- that is back after it (a job's clear starts in the swap's cycle)
  fr_w <= fr xor swap;
  we0 <= w_en_c when fr_w = '1' else '0';    -- buffer 0 is back when front = 1
  we1 <= w_en_c when fr_w = '0' else '0';
  sre0 <= sr_en when fr = '0' else '0';
  sre1 <= sr_en when fr = '1' else '0';

  u_c0 : entity work.gpu_mem_fb generic map (G_FLAT => G_FLAT)
    port map (clk => clk, we => we0, wa => w_addr_c, wd => w_col_c,
              re0 => sre0, ra0 => sr_addr, rd0 => rd0);
  u_c1 : entity work.gpu_mem_fb generic map (G_FLAT => G_FLAT)
    port map (clk => clk, we => we1, wa => w_addr_c, wd => w_col_c,
              re0 => sre1, ra0 => sr_addr, rd0 => rd1);
  u_d : entity work.gpu_mem_fb generic map (G_FLAT => G_FLAT)
    port map (clk => clk, we => w_en_c, wa => w_addr_c, wd => w_dep_c,
              re0 => dr_en, ra0 => dr_addr, rd0 => rdd);

  sr_data <= unsigned(rd0) when fr_d(3) = '0' else unsigned(rd1);
  dr_data <= unsigned(rdd);
  front <= fr;
  front_valid <= fv;
end architecture;
