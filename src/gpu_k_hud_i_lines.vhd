-- gpu_hud_lines: the HUD's frame side (design section 22.6, milestone M2): the
-- flags unit, the frame-setup sequencer, the frame tables in LUT RAM, and the two
-- line rasterisers with their line buffers, run on the look-ahead beam.
--
-- Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: none.
--
-- Equals hudhw.shape_line and hudhw.text_line on hudseq.to_frame, on every row.
--
-- Boundary:
--   setup (one cycle, in vertical blanking): vw and st are latched, the flags unit
--     runs, then the sequencer writes the frame's tables (seq_busy until done; it
--     must be done before la_row = V_TOTAL - 1, when row 0 is drawn: asserted).
--   Each line, at la_col = 0 of row r (r = V_TOTAL - 1 or r < V_ACTIVE - 1), both
--     rasterisers start on row r + 1 (row 0 after V_TOTAL - 1) into the bank of its
--     parity; each must be idle again by the next line's start (asserted; overrun
--     is the sticky flag of a miss).
--   The pixel side reads row la_row's bank at la_col for la_col < H_ACTIVE and
--     la_row < V_ACTIVE, and clears what it read. s_on/s_col (the shape buffer) and
--     t_code/t_col/t_over (the text buffer) follow LINES_LAT = 2 cycles after la_col.
-- Equals hudhw.shape_line and hudhw.text_line on every row (tests/vhdl/
-- test_vhdl_hud_lines.py); the tables equal hudseq.tables.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.gpu_hud_pkg.all;
use work.gpu_hud_const_pkg.all;

entity gpu_hud_lines is
  generic (G_FLAT : boolean := false);
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;
    setup      : in  std_logic;
    vw         : in  view_t;
    st         : in  hud_state_t;
    sight_en   : in  std_logic;
    la_col     : in  unsigned(10 downto 0);
    la_row     : in  unsigned(9 downto 0);
    s_on       : out std_logic;
    s_col      : out unsigned(11 downto 0);
    t_code     : out unsigned(1 downto 0);
    t_col      : out unsigned(11 downto 0);
    t_over     : out std_logic;
    -- the stamp's cells and runs (read by the stamp unit, M4)
    z_ra       : in  unsigned(5 downto 0) := (others => '0');
    z_rd       : out std_logic_vector(CELL_W - 1 downto 0);
    zr_ra      : in  unsigned(5 downto 0) := (others => '0');
    zr_rd      : out std_logic_vector(RROW_W - 1 downto 0);
    n_run      : out cnt4_t;
    -- status (tests)
    seq_busy   : out std_logic;
    seq_clocks : out unsigned(15 downto 0);
    sh_clocks  : out unsigned(10 downto 0);
    tx_clocks  : out unsigned(10 downto 0);
    overrun    : out std_logic
  );
end entity;

architecture rtl of gpu_hud_lines is
  constant LINES_LAT : natural := 2;
  signal vwq : view_t := VIEW_ZERO;
  signal stq : hud_state_t := HUD_RESET;
  signal fl : std_logic_vector(FL_BITS - 1 downto 0);
  signal regs : hud_regs_t;
  signal bcd : hud_bcd_t;
  signal setup_d : std_logic_vector(1 to 2) := (others => '0');
  signal busy : std_logic;

  signal s_we, r_we, c_we, z_we : std_logic;
  signal s_wa : unsigned(6 downto 0);
  signal s_ra : unsigned(6 downto 0) := (others => '0');
  signal s_wd : std_logic_vector(SROW_W - 1 downto 0);
  signal r_wa : unsigned(5 downto 0);
  signal r_ra : unsigned(5 downto 0) := (others => '0');
  signal r_wd : std_logic_vector(RROW_W - 1 downto 0);
  signal c_wa : unsigned(8 downto 0);
  signal c_ra : unsigned(8 downto 0) := (others => '0');
  signal z_wa : unsigned(5 downto 0);
  signal cz_wd : std_logic_vector(CELL_W - 1 downto 0);
  signal n_shape : unsigned(7 downto 0);
  signal nr : cnt4_t;

  type sram_t is array (0 to SHAPE_SLOTS - 1) of std_logic_vector(SROW_W - 1 downto 0);
  type rram_t is array (0 to RUN_SLOTS - 1) of std_logic_vector(RROW_W - 1 downto 0);
  type cram_t is array (0 to CELL_SLOTS - 1) of std_logic_vector(CELL_W - 1 downto 0);
  type zram_t is array (0 to ZCELL_SLOTS - 1) of std_logic_vector(CELL_W - 1 downto 0);
  signal sram : sram_t := (others => (others => '0'));
  signal rram : rram_t := (others => (others => '0'));
  signal cram : cram_t := (others => (others => '0'));
  signal zram : zram_t := (others => (others => '0'));

  signal go : std_logic := '0';
  signal y_t : unsigned(9 downto 0) := (others => '0');
  signal wbank : std_logic := '0';
  signal sh_busy, tx_busy : std_logic;
  signal px_en : std_logic := '0';
  signal px_x : unsigned(9 downto 0) := (others => '0');
  signal rbank : std_logic := '0';
  signal s_on1 : std_logic;
  signal s_col1 : unsigned(11 downto 0);
  signal ovr : std_logic := '0';
begin
  seq_busy <= busy;
  n_run <= nr;
  overrun <= ovr;

  u_flags : entity work.gpu_hud_flags
    port map (clk => clk, vw => vwq, st => stq, sight_en => sight_en, fl => fl, regs => regs, bcd => bcd);

  u_seq : entity work.gpu_hud_seq
    port map (clk => clk, rst => rst, start => setup_d(2), fl => fl, regs => regs, bcd => bcd, busy => busy,
              clocks => seq_clocks, s_we => s_we, s_wa => s_wa, s_wd => s_wd, n_shape => n_shape,
              r_we => r_we, r_wa => r_wa, r_wd => r_wd, n_run => nr, c_we => c_we, c_wa => c_wa,
              z_we => z_we, z_wa => z_wa, cz_wd => cz_wd);

  -- the frame tables: one write port (the sequencer), asynchronous reads
  process (clk)
  begin
    if rising_edge(clk) then
      if s_we = '1' then sram(to_integer(s_wa)) <= s_wd; end if;
      if r_we = '1' then rram(to_integer(r_wa)) <= r_wd; end if;
      if c_we = '1' then cram(to_integer(c_wa)) <= cz_wd; end if;
      if z_we = '1' then zram(to_integer(z_wa)) <= cz_wd; end if;
    end if;
  end process;

  u_shape : entity work.gpu_hud_shape
    port map (clk => clk, rst => rst, go => go, y_t => y_t, wbank => wbank, n_shape => n_shape,
              s_ra => s_ra, s_rd => sram(to_integer(s_ra)), busy => sh_busy, clocks => sh_clocks,
              px_en => px_en, px_x => px_x, rbank => rbank, s_on => s_on1, s_col => s_col1);

  u_text : entity work.gpu_hud_text generic map (G_FLAT => G_FLAT)
    port map (clk => clk, rst => rst, go => go, y_t => y_t, wbank => wbank, n_run => nr,
              r_ra => r_ra, r_rd => rram(to_integer(r_ra)), c_ra => c_ra, c_rd => cram(to_integer(c_ra)),
              busy => tx_busy, clocks => tx_clocks, px_en => px_en, px_x => px_x, rbank => rbank,
              t_code => t_code, t_col => t_col, t_over => t_over);

  z_rd <= zram(to_integer(z_ra));
  zr_rd <= rram(to_integer(zr_ra));

  -- the shape buffer's output, one more cycle to LINES_LAT
  process (clk)
  begin
    if rising_edge(clk) then
      s_on <= s_on1;
      s_col <= s_col1;
    end if;
  end process;

  -- the view and state latch, the frame setup's start, the lines
  process (clk)
    variable r : natural;
  begin
    if rising_edge(clk) then
      setup_d <= setup & setup_d(1);
      if setup = '1' then
        vwq <= vw;
        stq <= st;
      end if;
      go <= '0';
      r := to_integer(la_row);
      if la_col = 0 and (r = V_TOTAL - 1 or r < V_ACTIVE - 1) then
        assert busy = '0' and setup_d = "00" report "gpu_hud_lines: a row drawn during the frame setup"
          severity failure;
        if sh_busy = '1' or tx_busy = '1' then
          ovr <= '1';
          assert false report "gpu_hud_lines: a line rasteriser overran its line" severity failure;
        end if;
        go <= '1';
        if r = V_TOTAL - 1 then
          y_t <= (others => '0');
          wbank <= '0';
        else
          y_t <= to_unsigned(r + 1, 10);
          wbank <= not la_row(0);
        end if;
      end if;
      if la_row < V_ACTIVE and la_col < H_ACTIVE then px_en <= '1'; else px_en <= '0'; end if;
      px_x <= la_col(9 downto 0);
      rbank <= la_row(0);
      if rst = '1' then
        ovr <= '0';
        setup_d <= (others => '0');
      end if;
    end if;
  end process;

end architecture;
