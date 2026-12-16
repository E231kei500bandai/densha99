-- gpu_hud_shape: the HUD's shape rasteriser and its line buffer (design sections
-- 22.2 and 22.6; the twin's hudhw.shape_line, equal to hud2.shapes_row).
--
-- Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: none.
--
-- Equals hudhw.shape_line row by row, cycle count included.
--
-- Boundary: go (one cycle) draws row y_t into bank wbank from the frame's shape
-- table (s_ra out, s_rd in: the table's asynchronous LUT-RAM read); busy until the
-- row is drawn; clocks: the last row's cycles. The pixel side reads bank rbank at
-- px_x when px_en is high and clears what it read; s_on and s_col follow one cycle
-- later. A row's bank is written only while the other is read (the parent alternates
-- them by row), so the buffer's single write port serves both.
-- Per shape (hudhw.shape_line, cycles equal to hudhw's model):
--   RD   the row (a register)
--   C1   rect: on the row; el, er = xl + sl (y - y0), xr + sr (y - y0) in 16ths
--        (sl, sr below 32: five shift-adds, no multiplier); disc: on the row and
--        its half width from DISC_H; the colour (flat, or the gradient's row)
--   C2   the end pixels by hud2's coverage rule (in when their 16-px cell overlaps
--        the span by 8 or more), clamped to the screen
--   SPAN one 8-pixel block a cycle (lanes x & 7, address x >> 3); later shapes
--        overwrite earlier ones.
-- Longest-path candidate: C1's multiply by shift-adds plus the add of xl (18 bits).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_hud_pkg.all;
use work.gpu_hud_const_pkg.all;

entity gpu_hud_shape is
  port (
    clk     : in  std_logic;
    rst     : in  std_logic;
    go      : in  std_logic;
    y_t     : in  unsigned(9 downto 0);
    wbank   : in  std_logic;
    n_shape : in  unsigned(7 downto 0);
    s_ra    : out unsigned(6 downto 0) := (others => '0');
    s_rd    : in  std_logic_vector(SROW_W - 1 downto 0);
    busy    : out std_logic;
    clocks  : out unsigned(10 downto 0);
    px_en   : in  std_logic;
    px_x    : in  unsigned(9 downto 0);
    rbank   : in  std_logic;
    s_on    : out std_logic;
    s_col   : out unsigned(11 downto 0)
  );
end entity;

architecture rtl of gpu_hud_shape is
  type st_t is (S_IDLE, S_READ, S_C1, S_C2, S_SPAN);
  signal state : st_t := S_IDLE;
  signal idx : natural range 0 to 255 := 0;
  signal y : signed(11 downto 0) := (others => '0');
  signal wb : std_logic := '0';
  signal cyc : unsigned(10 downto 0) := (others => '0');
  signal sr : srow_t;
  signal on_row : boolean := false;
  signal el, er : signed(18 downto 0) := (others => '0');
  signal col : unsigned(11 downto 0) := (others => '0');
  signal lo_px, hi_px : natural range 0 to 1023 := 0;
  signal blk, blk_last : natural range 0 to 127 := 0;

  -- the line buffer: bank b, lane l is memory b * 8 + l, 100 words of on & colour
  type lane_t is array (0 to 99) of std_logic_vector(12 downto 0);
  attribute ram_style : string;
  type q_t is array (0 to 15) of std_logic_vector(12 downto 0);
  signal q : q_t;
  signal lane_we : std_logic_vector(0 to 7);
  signal draw : std_logic;

  -- sl * dy by shift-adds (|sl| < 32)
  function mul_s(s : signed(5 downto 0); d : signed(11 downto 0)) return signed is
    variable a : unsigned(5 downto 0);
    variable acc : signed(18 downto 0) := (others => '0');
  begin
    if s < 0 then a := unsigned(-s); else a := unsigned(s); end if;
    for bit in 0 to 4 loop
      if a(bit) = '1' then
        acc := acc + shift_left(resize(d, 19), bit);
      end if;
    end loop;
    if s < 0 then return -acc; end if;
    return acc;
  end function;

begin
  busy <= '0' when state = S_IDLE else '1';
  s_ra <= to_unsigned(idx, 7) when idx < 128 else (others => '0');
  draw <= '1' when state = S_SPAN else '0';

  gen_lane_we : for l in 0 to 7 generate
    lane_we(l) <= '1' when blk * 8 + l >= lo_px and blk * 8 + l < hi_px else '0';
  end generate;

  -- the 16 memories: a single port each, the drawing side or the pixel side
  gen_mem : for m in 0 to 15 generate
    function bank_of(k : natural) return std_logic is
    begin
      if k >= 8 then return '1'; end if;
      return '0';
    end function;
    constant B : std_logic := bank_of(m);
    constant L : natural := to_integer(to_unsigned(m, 4)(2 downto 0));
    signal addr : natural range 0 to 127;
    signal mem : lane_t := (others => (others => '0'));
    attribute ram_style of mem : signal is "distributed";
    signal writing, we : std_logic;
    signal wd : std_logic_vector(12 downto 0);
  begin
    writing <= '1' when B = wb and draw = '1' else '0';
    addr <= blk when writing = '1' else to_integer(px_x(9 downto 3));
    q(m) <= mem(addr) when addr < 100 else (others => '0');
    -- Drawing owns its bank even when this lane is masked off.
    wd <= '1' & std_logic_vector(col) when writing = '1' else (others => '0');
    we <= '0' when addr >= 100 else
          lane_we(L) when writing = '1' else
          px_en when B = rbank and to_integer(px_x(2 downto 0)) = L else '0';
    process (clk)
    begin
      if rising_edge(clk) then
        if we = '1' then
          mem(addr) <= wd;
        end if;
      end if;
    end process;
  end generate;

  pixel : process (clk)
    variable m : natural range 0 to 15;
    variable w : std_logic_vector(12 downto 0);
  begin
    if rising_edge(clk) then
      if rbank = '1' then m := 8; else m := 0; end if;
      m := m + to_integer(px_x(2 downto 0));
      w := q(m);
      if px_en = '1' then
        s_on <= w(12);
        s_col <= unsigned(w(11 downto 0));
      else
        s_on <= '0';
        s_col <= (others => '0');
      end if;
    end if;
  end process;

  raster : process (clk)
    variable dy : signed(11 downto 0);
    variable r, cy, jj, h, g, gi : integer;
    variable xa, xb : integer;
    variable cnt : integer;
  begin
    if rising_edge(clk) then
      if state /= S_IDLE then
        cyc <= cyc + 1;
      end if;
      case state is
        when S_IDLE =>
          if go = '1' then
            idx <= 0;
            y <= signed(resize(y_t, 12));
            wb <= wbank;
            cyc <= to_unsigned(1, 11);
            state <= S_READ;
          end if;

        when S_READ =>
          if idx = to_integer(n_shape) then
            clocks <= cyc;
            state <= S_IDLE;
          else
            sr <= unpack(s_rd);
            state <= S_C1;
          end if;

        when S_C1 =>
          -- the colour: flat, or the gradient's row (clamped)
          if sr.grad = 0 then
            col <= sr.colour;
          else
            g := to_integer(sr.grad) - 1;
            gi := to_integer(y) - GRAD_Y(g);
            if gi < 0 then gi := 0; end if;
            if gi > GRAD_LEN(g) - 1 then gi := GRAD_LEN(g) - 1; end if;
            col <= to_unsigned(GRAD_ROM(GRAD_BASE(g) + gi), 12);
          end if;
          if sr.disc = '1' then
            r := DISC_RAD(to_integer(sr.y1));
            cy := to_integer(sr.y0);
            on_row <= cy - r - 1 <= to_integer(y) and to_integer(y) <= cy + r;
            if to_integer(y) >= cy then jj := to_integer(y) - cy; else jj := cy - to_integer(y) - 1; end if;
            if jj > r then jj := r; end if;
            if jj < 0 then jj := 0; end if;
            h := DISC_H(DISC_BASE(to_integer(sr.y1)) + jj);
            -- a disc's span in pixels: [cx - h, cx + h)
            el <= resize(sr.xl, 19) - h;
            er <= resize(sr.xl, 19) + h;
          else
            on_row <= sr.y0 <= y and y < sr.y1;
            dy := y - sr.y0;
            el <= resize(sr.xl, 19) + mul_s(sr.sl, dy);
            er <= resize(sr.xr, 19) + mul_s(sr.sr, dy);
          end if;
          state <= S_C2;

        when S_C2 =>
          if not on_row then
            idx <= idx + 1;
            state <= S_READ;
          else
            if sr.disc = '1' then
              xa := to_integer(el);
              xb := to_integer(er) - 1;
            elsif er <= el then
              xa := 1;
              xb := 0;
            else
              -- hudhw.shape_span: the end pixels by the coverage rule
              xa := to_integer(shift_right(el, 4));
              cnt := 16 * xa + 16;
              if cnt > to_integer(er) then cnt := to_integer(er); end if;
              if cnt - to_integer(el) < 8 then xa := xa + 1; end if;
              xb := to_integer(shift_right(er - 1, 4));
              cnt := 16 * xb;
              if cnt < to_integer(el) then cnt := to_integer(el); end if;
              if to_integer(er) - cnt < 8 then xb := xb - 1; end if;
            end if;
            if xa < 0 then xa := 0; end if;
            if xb > 799 then xb := 799; end if;
            if xb < xa then
              idx <= idx + 1;
              state <= S_READ;
            else
              lo_px <= xa;
              hi_px <= xb + 1;
              blk <= to_integer(shift_right(to_unsigned(xa, 10), 3));
              blk_last <= to_integer(shift_right(to_unsigned(xb, 10), 3));
              state <= S_SPAN;
            end if;
          end if;

        when S_SPAN =>
          if blk = blk_last then
            idx <= idx + 1;
            state <= S_READ;
          else
            blk <= blk + 1;
          end if;
      end case;
      if rst = '1' then
        state <= S_IDLE;
      end if;
    end if;
  end process;

end architecture;
