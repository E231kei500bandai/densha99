-- densha_render: view in, 12-bit colour out (architecture §6, ruling R33).
--
-- Drafted with generative AI (Claude Opus, Stage 1 coder session); no course
-- starting point.
--
-- M3 state: the control structure of the renderer drawing a TEST PATTERN
-- (tests/vhdl/pattern.py is its Python twin). What is real and stays:
--   * setup handling: view latched on every setup pulse; a pulse outside
--     vertical blanking is held and acted on at row V_ACTIVE; a pulse while
--     frame setup is busy restarts it from the newer view; reset requests a
--     frame setup of VIEW_ZERO.
--   * frame setup: a sequential FSM run in vertical blanking; fs_cycles counts
--     the cycles from the accepted setup to the last frame-register write.
--   * line setup: starts on line_tick when the next row is visible, writes the
--     NEXT bank of line registers; one commit at col = H_TOTAL-1 copies it to
--     the CURRENT bank, which the pixel path reads. ls_cycles counts it.
--   * pixel path of RENDER_LATENCY stages, hsync/vsync/active delayed to match,
--     rgb zero outside active.
-- The pattern: rows 16k..16k+15 (k < 28) show the bits of view field k as
-- 24 stripes of 32 px; elsewhere (x xor base(y) xor cell(y, x>>4) << 6),
-- with base(y) = (y * (chk + 1)) mod 4096 from one registered multiply in line
-- setup, chk = sum of the fields mod 4096 from frame setup, and a 50-cell line
-- buffer cell(y, i) = (5i + y) mod 64 filled one cell per cycle.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;

entity densha_render is
  port (
    clk       : in  std_logic;
    rst       : in  std_logic;
    col       : in  unsigned(10 downto 0);
    row       : in  unsigned(9 downto 0);
    active    : in  std_logic;
    hsync_in  : in  std_logic;
    vsync_in  : in  std_logic;
    line_tick : in  std_logic;
    setup     : in  std_logic;
    view      : in  view_t;
    rgb       : out unsigned(11 downto 0);
    hsync     : out std_logic;
    vsync     : out std_logic
  );
end entity;

architecture rtl of densha_render is

  constant L : natural := RENDER_LATENCY;

  function sync_off return std_logic is
  begin
    if SYNC_ACTIVE = 1 then return '0'; end if;
    return '1';
  end function;
  constant SYNC_OFF_LVL : std_logic := sync_off;
  constant CELLS : natural := LINEBUF_CELLS;           -- 50

  -- ---------------------------------------------------------- setup control
  signal view_pend : view_t := VIEW_ZERO;              -- latched on every setup pulse
  signal view_cur  : view_t := VIEW_ZERO;              -- the view this frame is drawn from
  signal setup_req : std_logic := '1';                 -- a setup waiting for vblank

  -- ------------------------------------------------------------ frame setup
  type fs_state_t is (FS_IDLE, FS_FIELDS, FS_FIN);
  signal fs_state  : fs_state_t := FS_IDLE;
  signal fs_busy   : std_logic := '0';
  signal fs_done   : std_logic := '0';                 -- one cycle, with the last write
  signal fs_cycles : unsigned(15 downto 0) := (others => '0');   -- saturates at 65535
  signal fs_idx    : natural range 0 to VIEW_FIELDS - 1 := 0;
  signal fs_chk    : unsigned(11 downto 0) := (others => '0');   -- sum mod 4096 by design

  -- frame registers (written only by frame setup)
  type ftab_t is array (0 to VIEW_FIELDS - 1) of view_field_t;
  signal f_tab  : ftab_t := (others => (others => '0'));
  signal f_chk1 : unsigned(12 downto 0) := (others => '0');      -- chk + 1, max 4096

  -- ------------------------------------------------------------- line setup
  type ls_state_t is (LS_IDLE, LS_MUL, LS_FILL, LS_END);
  signal ls_state  : ls_state_t := LS_IDLE;
  signal ls_busy   : std_logic := '0';
  signal ls_done   : std_logic := '0';                 -- one cycle, with the last write
  signal ls_cycles : unsigned(8 downto 0) := (others => '0');    -- max 511, budget 240
  signal ls_ready  : std_logic := '0';                 -- next bank complete, awaiting commit
  signal ls_y      : unsigned(9 downto 0) := (others => '0');
  signal ls_i      : natural range 0 to CELLS - 1 := 0;
  signal ls_cv     : unsigned(5 downto 0) := (others => '0');    -- 5i + y mod 64, by design
  signal ls_mstep  : natural range 0 to 3 := 0;
  -- line-setup multiplier: registered operands, registered product (DSP48E1 inferred)
  signal mul_a : unsigned(9 downto 0)  := (others => '0');
  signal mul_b : unsigned(12 downto 0) := (others => '0');
  signal mul_p : unsigned(22 downto 0) := (others => '0');

  -- line registers: one record, two banks
  type cells_t is array (0 to CELLS - 1) of unsigned(5 downto 0);
  type line_regs_t is record
    base  : unsigned(11 downto 0);
    band  : std_logic;
    field : view_field_t;
    cells : cells_t;
  end record;
  constant LINE_ZERO : line_regs_t := ((others => '0'), '0', (others => '0'),
                                       (others => (others => '0')));
  signal lr_next : line_regs_t := LINE_ZERO;
  signal lr_cur  : line_regs_t := LINE_ZERO;

  -- ------------------------------------------------------------- pixel path
  type rgb_pipe_t is array (2 to L) of unsigned(11 downto 0);
  signal p_rgb : rgb_pipe_t := (others => (others => '0'));
  signal act_d, hs_d, vs_d : std_logic_vector(1 to L) := (others => '0');
  signal p1_stripe : std_logic := '0';
  signal p1_bit    : std_logic := '0';
  signal p1_x      : unsigned(11 downto 0) := (others => '0');
  signal p1_cell   : unsigned(5 downto 0) := (others => '0');

begin

  assert L >= 2 and L <= 8 report "RENDER_LATENCY must be 2..8" severity failure;

  -- ------------------------------------------------ setup control and frame setup
  frame_setup : process (clk)
    variable vblank : boolean;
    variable src    : view_t;
  begin
    if rising_edge(clk) then
      fs_done <= '0';
      if rst = '1' then
        view_pend <= VIEW_ZERO;
        setup_req <= '1';
        fs_state  <= FS_IDLE;
        fs_busy   <= '0';
        fs_cycles <= (others => '0');
      else
        vblank := row >= V_ACTIVE;
        if setup = '1' then
          view_pend <= view;
          src := view;
        else
          src := view_pend;
        end if;

        if (setup = '1' or setup_req = '1') and vblank then
          -- accept (or restart from) the newest view
          view_cur  <= src;
          setup_req <= '0';
          fs_state  <= FS_FIELDS;
          fs_busy   <= '1';
          fs_idx    <= 0;
          fs_chk    <= (others => '0');
          fs_cycles <= to_unsigned(1, fs_cycles'length);
        else
          if setup = '1' then
            setup_req <= '1';                          -- outside vblank: hold it
          end if;
          if fs_busy = '1' and fs_cycles /= 2 ** fs_cycles'length - 1 then
            fs_cycles <= fs_cycles + 1;
          end if;
          case fs_state is
            when FS_IDLE =>
              null;
            when FS_FIELDS =>
              f_tab(fs_idx) <= view_field(view_cur, fs_idx);
              fs_chk <= fs_chk + view_field(view_cur, fs_idx)(11 downto 0);
              if fs_idx = VIEW_FIELDS - 1 then
                fs_state <= FS_FIN;
              else
                fs_idx <= fs_idx + 1;
              end if;
            when FS_FIN =>
              f_chk1   <= resize(fs_chk, 13) + 1;
              fs_state <= FS_IDLE;
              fs_busy  <= '0';
              fs_done  <= '1';
            when others =>
              fs_state <= FS_IDLE;
          end case;
        end if;
      end if;
    end if;
  end process;

  -- ------------------------------------------------------------- line setup
  line_setup : process (clk)
    variable k : unsigned(5 downto 0);
  begin
    if rising_edge(clk) then
      ls_done <= '0';
      mul_p <= mul_a * mul_b;                          -- DSP48E1: AREG/BREG + PREG
      if rst = '1' then
        ls_state <= LS_IDLE;
        ls_busy  <= '0';
        ls_ready <= '0';
        ls_cycles <= (others => '0');
      else
        if ls_busy = '1' and ls_cycles /= 2 ** ls_cycles'length - 1 then
          ls_cycles <= ls_cycles + 1;
        end if;
        case ls_state is
          when LS_IDLE =>
            if line_tick = '1' and (row = V_TOTAL - 1 or row < V_ACTIVE - 1) then
              if row = V_TOTAL - 1 then
                ls_y <= (others => '0');
              else
                ls_y <= row + 1;
              end if;
              ls_state  <= LS_MUL;
              ls_busy   <= '1';
              ls_ready  <= '0';
              ls_cycles <= to_unsigned(1, ls_cycles'length);
              ls_mstep  <= 0;
            end if;
          when LS_MUL =>
            -- step 0: operands in; 1: product registers; 2: product out
            case ls_mstep is
              when 0 =>
                mul_a <= ls_y;
                mul_b <= f_chk1;
                k := ls_y(9 downto 4);
                if k < VIEW_FIELDS then
                  lr_next.band  <= '1';
                  lr_next.field <= f_tab(to_integer(k));
                else
                  lr_next.band  <= '0';
                  lr_next.field <= (others => '0');
                end if;
                ls_mstep <= 1;
              when 1 =>
                ls_mstep <= 2;
              when others =>
                lr_next.base <= mul_p(11 downto 0);
                ls_i  <= 0;
                ls_cv <= ls_y(5 downto 0);
                ls_state <= LS_FILL;
            end case;
          when LS_FILL =>
            lr_next.cells(ls_i) <= ls_cv;
            ls_cv <= ls_cv + 5;
            if ls_i = CELLS - 1 then
              ls_state <= LS_END;
            else
              ls_i <= ls_i + 1;
            end if;
          when LS_END =>
            ls_busy  <= '0';
            ls_done  <= '1';
            ls_ready <= '1';
            ls_state <= LS_IDLE;
          when others =>
            ls_state <= LS_IDLE;
        end case;

        -- the one commit per line, while the pixel pipeline is empty
        if col = H_TOTAL - 1 and ls_ready = '1' then
          lr_cur   <= lr_next;
          ls_ready <= '0';
        end if;
      end if;
    end if;
  end process;

  -- ------------------------------------------------------------- pixel path
  pixel : process (clk)
    variable j : natural range 0 to 31;
    variable c : natural range 0 to 63;
  begin
    if rising_edge(clk) then
      -- stage 1: column-derived values and the line-buffer read (50:1 mux)
      j := to_integer(col(9 downto 5));
      if lr_cur.band = '1' and j < 24 then
        p1_stripe <= '1';
        p1_bit    <= lr_cur.field(j);
      else
        p1_stripe <= '0';
        p1_bit    <= '0';
      end if;
      c := to_integer(col(9 downto 4));
      if c < CELLS then
        p1_cell <= lr_cur.cells(c);
      else
        p1_cell <= (others => '0');
      end if;
      p1_x <= resize(col(9 downto 0), 12);

      -- stage 2: the pattern colour, gated by active
      if act_d(1) = '0' then
        p_rgb(2) <= (others => '0');
      elsif p1_stripe = '1' then
        if p1_bit = '1' then
          p_rgb(2) <= x"EEE";
        else
          p_rgb(2) <= x"222";
        end if;
      else
        p_rgb(2) <= p1_x xor lr_cur.base xor shift_left(resize(p1_cell, 12), 6);
      end if;

      -- stages 3..L: delay to RENDER_LATENCY
      for s in 3 to L loop
        p_rgb(s) <= p_rgb(s - 1);
      end loop;

      -- sync and active, delayed by the same L stages
      act_d <= active & act_d(1 to L - 1);
      hs_d  <= hsync_in & hs_d(1 to L - 1);
      vs_d  <= vsync_in & vs_d(1 to L - 1);
      if rst = '1' then
        act_d <= (others => '0');
        hs_d  <= (others => SYNC_OFF_LVL);
        vs_d  <= (others => SYNC_OFF_LVL);
      end if;
    end if;
  end process;

  rgb   <= p_rgb(L);
  hsync <= hs_d(L);
  vsync <= vs_d(L);

end architecture;
