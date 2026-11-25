-- vga_timing: 800x600 @ 60.317 Hz raster counters, sync, line and frame ticks
-- (architecture §2, §6).
--
-- Starting point: the course Lab 3 vga_sync.vhd
--   (/home/opc/ene/work/cpe-487/lab-3/materials/vga_sync.vhd).
-- Drafted with generative AI (Claude Opus, Stage 1 coder session) from that file.
-- What changed from the lab file:
--   * ieee.numeric_std instead of std_logic_unsigned; unsigned counters with
--     the contract widths (col 11 bits, row 10 bits).
--   * hsync is exactly H_SYNC (128) cycles; the lab's inclusive "<=" made it 129.
--   * vsync is exactly V_SYNC (4) lines; the lab's made it 5.
--   * row advances at the end of the line (col = H_TOTAL-1); the lab advanced
--     v_cnt at h_cnt = 859, part-way through the front porch.
--   * colour gating removed (densha_render owns rgb); added active, line_tick,
--     frame_tick and frame_ctr.
--   * synchronous reset to row 600, col 0 (ruling R33): the first cycle after
--     reset shows frame_tick, so the first frame drawn is a whole one.
--   * timing numbers are generics, fed from densha_const_pkg (consts.py).
-- Every output is a register; col, row, active, hsync, vsync and the ticks
-- of one cycle all describe the same raster position.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity vga_timing is
  generic (
    H_ACTIVE    : positive;   -- 800
    H_FP        : positive;   -- 40
    H_SYNC      : positive;   -- 128
    H_TOTAL     : positive;   -- 1056
    V_ACTIVE    : positive;   -- 600
    V_FP        : positive;   -- 1
    V_SYNC      : positive;   -- 4
    V_TOTAL     : positive;   -- 628
    SYNC_ACTIVE : natural     -- 0 = active-low (ruling R14)
  );
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;
    col        : out unsigned(10 downto 0);   -- 0 .. H_TOTAL-1
    row        : out unsigned(9 downto 0);    -- 0 .. V_TOTAL-1
    active     : out std_logic;
    hsync      : out std_logic;
    vsync      : out std_logic;
    line_tick  : out std_logic;               -- col = H_ACTIVE
    frame_tick : out std_logic;               -- row = V_ACTIVE, col = 0
    frame_ctr  : out unsigned(7 downto 0)     -- free-running, wraps 255 -> 0 by design
  );
end entity;

architecture rtl of vga_timing is
  function level(active_high : natural) return std_logic is
  begin
    if active_high = 1 then
      return '1';
    end if;
    return '0';
  end function;

  constant ON_LVL  : std_logic := level(SYNC_ACTIVE);
  constant OFF_LVL : std_logic := not ON_LVL;

  signal col_r   : unsigned(10 downto 0) := (others => '0');   -- max H_TOTAL-1 = 1055
  signal row_r   : unsigned(9 downto 0)  := (others => '0');   -- max V_TOTAL-1 = 627
  signal fctr_r  : unsigned(7 downto 0)  := (others => '0');   -- wraps by design
  signal held_r  : std_logic := '1';     -- '1' while in reset: next cycle is (600, 0) again
  signal act_r, hs_r, vs_r, lt_r, ft_r : std_logic := '0';
begin

  process (clk)
    variable c : unsigned(10 downto 0);
    variable r : unsigned(9 downto 0);
    variable f : unsigned(7 downto 0);
  begin
    if rising_edge(clk) then
      if rst = '1' then
        c := (others => '0');
        r := to_unsigned(V_ACTIVE, 10);
        f := (others => '0');
        held_r <= '1';
      elsif held_r = '1' then
        -- first cycle out of reset: stay on (V_ACTIVE, 0) and show frame_tick
        c := col_r;
        r := row_r;
        f := fctr_r;
        held_r <= '0';
      else
        c := col_r;
        r := row_r;
        f := fctr_r;
        if c = H_TOTAL - 1 then
          c := (others => '0');
          if r = V_TOTAL - 1 then
            r := (others => '0');
          else
            r := r + 1;
          end if;
        else
          c := c + 1;
        end if;
        if c = 0 and r = V_ACTIVE then
          f := f + 1;              -- the frame counter changes with frame_tick
        end if;
      end if;

      col_r  <= c;
      row_r  <= r;
      fctr_r <= f;

      if c < H_ACTIVE and r < V_ACTIVE then
        act_r <= '1';
      else
        act_r <= '0';
      end if;
      if c >= H_ACTIVE + H_FP and c < H_ACTIVE + H_FP + H_SYNC then
        hs_r <= ON_LVL;
      else
        hs_r <= OFF_LVL;
      end if;
      if r >= V_ACTIVE + V_FP and r < V_ACTIVE + V_FP + V_SYNC then
        vs_r <= ON_LVL;
      else
        vs_r <= OFF_LVL;
      end if;
      if c = H_ACTIVE and rst = '0' then
        lt_r <= '1';
      else
        lt_r <= '0';
      end if;
      if c = 0 and r = V_ACTIVE and rst = '0' then
        ft_r <= '1';
      else
        ft_r <= '0';
      end if;
    end if;
  end process;

  col        <= col_r;
  row        <= row_r;
  active     <= act_r;
  hsync      <= hs_r;
  vsync      <= vs_r;
  line_tick  <= lt_r;
  frame_tick <= ft_r;
  frame_ctr  <= fctr_r;

end architecture;
