-- gpu_raster: the edge walk of one set-up triangle, one covered pixel a cycle
-- (architecture §7b; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals raster.spans (the rows and [xl, xr) spans, clipped to the buffer) and
-- raster.row_starts (the accumulators at each row's first pixel, which a twin test
-- holds equal to raster.attributes' closed form); within a row the accumulators step
-- by pstep = 16 gx. Boundary: the pixel stream (px_v, px_x, px_y, px_acc), covered
-- pixels row by row, left to right, as raster.coverage orders them.
--
-- Cycles, as COST charges them: start is the first cycle of the first row; each row
-- takes 4 cycles (load or idle, latch the span, step the walkers, branch) and then
-- one cycle per covered pixel; a triangle with any pixel then drains for 16 cycles,
-- the pixel pipeline's depth. done is high in the last cycle, so the triangle took
-- 4 rows + tested (+ 16) cycles, start and done included. A record with no rows
-- (first >= fin) is never started: gpu_setup does not hand it over.
--
-- The edge DDAs are raster.edge_px: q += qs, r += rs, and a carry (r >= D: r -= D,
-- q += 1). The left edge (long A -> C when B is right of it, else A -> B then B -> C
-- from row mid, a reload) carries the row-start values e, stepped by s1 on its
-- carry and s0 otherwise; the column-0 walker col0 steps by cstep every row and is
-- used when the left edge's pixel is left of the buffer.
-- Longest-path candidate (Stage 1b draft H2b, the 56-bit accumulators): each sum
-- (acc + pstep, e + s0/s1, col0 + cstep) is one 56-bit carry chain into a register
-- here; the clamp that follows is in gpu_pixel's first stage, after acc's register.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity gpu_raster is
  port (
    clk    : in  std_logic;
    rst    : in  std_logic := '0';     -- one reset for every block (arch. §1 rule 2)
    start  : in  std_logic;
    rec    : in  rrec_t;
    done   : out std_logic;
    ph_row, ph_pix, ph_drain : out std_logic;   -- the cycle's charge: span, pixel, drain
    px_v   : out std_logic;
    px_x   : out unsigned(8 downto 0);
    px_y   : out row_t;
    px_acc : out acc3_t
  );
end entity;

architecture rtl of gpu_raster is
  type state_t is (S_IDLE, S_ROW, S_PIX, S_DRAIN);
  signal st : state_t := S_IDLE;
  signal rc : natural range 0 to 3 := 0;
  signal dcnt : natural range 0 to 15 := 0;
  signal r : rrec_t := RREC_ZERO;              -- the record, latched at start
  signal lq, sq : eq_t := (others => '0');     -- long and short edge pixel
  signal lr, sr : er_t := (others => '0');
  signal sqs : eq_t := (others => '0');        -- the short segment's step and D
  signal srs, sd : er_t := (others => '0');
  signal e, es0, es1, col0 : acc3_t := (others => (others => '0'));
  signal py, ycur : row_t := (others => '0');
  signal x, xend : signed(eq_t'length downto 0) := (others => '0');
  signal npos : std_logic := '0';
  signal anypix : std_logic := '0';
  signal acc : acc3_t := (others => (others => '0'));

  procedure dda(q : inout eq_t; rr : inout er_t; qs : in eq_t; rs, d : in er_t; c : out std_logic) is
    variable t : er_t;
  begin
    q := q + qs;
    t := rr + rs;
    if t >= d then
      rr := t - d;
      q := q + 1;
      c := '1';
    else
      rr := t;
      c := '0';
    end if;
  end procedure;
begin
  assert G_BW < 512 and G_BH < 256 report "gpu_raster: buffer size and port widths" severity failure;

  process (clk)
    variable vlq, vsq : eq_t;
    variable vlr, vsr : er_t;
    variable cl, cs, carry : std_logic;
    variable left, right : eq_t;
    variable xl, xr : signed(eq_t'length downto 0);
    variable fin_now : boolean;
  begin
    if rising_edge(clk) then
      case st is
        when S_IDLE =>
          if start = '1' then
            -- the start cycle is row first's cycle 0: load the walkers
            r <= rec;
            lq <= rec.l.q; lr <= rec.l.r;
            if rec.mid > rec.first then
              sq <= rec.s1.q; sr <= rec.s1.r; sqs <= rec.s1.qs; srs <= rec.s1.rs; sd <= rec.s1.d;
            else
              sq <= rec.s2.q; sr <= rec.s2.r; sqs <= rec.s2.qs; srs <= rec.s2.rs; sd <= rec.s2.d;
            end if;
            if rec.b_right = '1' or rec.mid > rec.first then
              e <= rec.e1.e; es0 <= rec.e1.s0; es1 <= rec.e1.s1;
            else
              e <= rec.e2.e; es0 <= rec.e2.s0; es1 <= rec.e2.s1;
            end if;
            col0 <= rec.col0;
            py <= rec.first;
            anypix <= '0';
            st <= S_ROW;
            rc <= 1;
          end if;

        when S_ROW =>
          case rc is
            when 0 =>
              rc <= 1;
            when 1 =>
              -- the span of row py, clipped to the buffer, and its first value
              if r.b_right = '1' then
                left := lq; right := sq;
              else
                left := sq; right := lq;
              end if;
              xl := resize(left, xl'length);
              if xl < 0 then xl := (others => '0'); end if;
              xr := resize(right, xr'length);
              if xr > G_BW then xr := to_signed(G_BW, xr'length); end if;
              x <= xl;
              xend <= xr;
              if xr > xl then npos <= '1'; else npos <= '0'; end if;
              if left < 0 then
                acc <= col0;
              else
                acc <= e;
              end if;
              ycur <= py;
              rc <= 2;
            when 2 =>
              -- step every walker to the next row
              vlq := lq; vlr := lr; vsq := sq; vsr := sr;
              dda(vlq, vlr, r.l.qs, r.l.rs, r.l.d, cl);
              dda(vsq, vsr, sqs, srs, sd, cs);
              if r.b_right = '1' then carry := cl; else carry := cs; end if;
              lq <= vlq; lr <= vlr;
              for k in 0 to 2 loop
                col0(k) <= col0(k) + r.cstep(k);
              end loop;
              if py + 1 = r.mid and r.mid > r.first then
                -- the middle vertex: the short edge (and a short left edge) reload
                sq <= r.s2.q; sr <= r.s2.r; sqs <= r.s2.qs; srs <= r.s2.rs; sd <= r.s2.d;
                if r.b_right = '1' then
                  for k in 0 to 2 loop
                    if carry = '1' then e(k) <= e(k) + es1(k); else e(k) <= e(k) + es0(k); end if;
                  end loop;
                else
                  e <= r.e2.e; es0 <= r.e2.s0; es1 <= r.e2.s1;
                end if;
              else
                sq <= vsq; sr <= vsr;
                for k in 0 to 2 loop
                  if carry = '1' then e(k) <= e(k) + es1(k); else e(k) <= e(k) + es0(k); end if;
                end loop;
              end if;
              py <= py + 1;
              rc <= 3;
            when 3 =>
              rc <= 0;
              if npos = '1' then
                st <= S_PIX;
              elsif py = r.fin then
                if anypix = '1' then
                  st <= S_DRAIN; dcnt <= 0;
                else
                  st <= S_IDLE;
                end if;
              end if;
          end case;

        when S_PIX =>
          anypix <= '1';
          x <= x + 1;
          for k in 0 to 2 loop
            acc(k) <= acc(k) + r.pstep(k);
          end loop;
          if x + 1 = xend then
            if py = r.fin then
              st <= S_DRAIN; dcnt <= 0;
            else
              st <= S_ROW; rc <= 0;
            end if;
          end if;

        when S_DRAIN =>
          if dcnt = 15 then
            st <= S_IDLE;
          else
            dcnt <= dcnt + 1;
          end if;
      end case;
      -- reset (ruling R71: one reset for every block): back to idle, nothing of the
      -- old job runs on
      if rst = '1' then
        st <= S_IDLE;
      end if;
    end if;
  end process;

  done <= '1' when (st = S_DRAIN and dcnt = 15) or
                   (st = S_ROW and rc = 3 and npos = '0' and py = r.fin and anypix = '0')
          else '0';
  px_v <= '1' when st = S_PIX else '0';
  ph_row <= '1' when st = S_ROW or (st = S_IDLE and start = '1') else '0';
  ph_pix <= '1' when st = S_PIX else '0';
  ph_drain <= '1' when st = S_DRAIN else '0';
  px_x <= unsigned(x(8 downto 0));
  px_y <= ycur;
  px_acc <= acc;
end architecture;
