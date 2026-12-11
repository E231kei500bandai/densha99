-- tb_gpu_hud_face: gpu_hud_lines, gpu_hud_stamp and gpu_hud_face together, wired as
-- gpu_hud wires them, with the HUD state given (Stage 5c M3, M4) over whole frames. Drafted with generative AI (Claude Opus
-- 5.5, Stage 5c lead session); starting point: tests/vhdl/tb_gpu_hud_lines.vhd.
--
-- Per view k (VIEWS & k, STATES & k as tb_gpu_hud_lines reads them): the beam from
-- row V_ACTIVE + 1 (setup pulsed at its column 0) through blanking and every row,
-- the base picture base(x, y) = (x * 37 + y * 1173 + (x xor y) * 256) mod 4096 fed
-- BASE_LAT cycles after the column, the face's pixel taken FACE_LAT after.
-- Dumps "V k" and then a line "y zk p0 .. p799" a row (zk: the stamp's ink
-- rasteriser's cycles on the line before the row, for row y + 3). Prints
-- "TB_GPU_HUD_FACE PASS n=<views> overrun=<0|1>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.gpu_hud_pkg.all;
use work.tb_util_pkg.all;

entity tb_gpu_hud_face is
  generic (VIEWS : string; STATES : string; NVIEWS : positive; DUMP : string);
end entity;

architecture sim of tb_gpu_hud_face is
  constant BASE_LAT : natural := 5;
  constant FACE_LAT : natural := 23;
  signal clk : std_logic := '0';
  signal stop : boolean := false;
  signal rst : std_logic := '0';
  signal setup : std_logic := '0';
  signal vw : view_t := VIEW_ZERO;
  signal st : hud_state_t := HUD_RESET;
  signal sight_en : std_logic := '0';
  signal la_col : unsigned(10 downto 0) := (others => '0');
  signal la_row : unsigned(9 downto 0) := (others => '0');
  signal s_on, t_over, overrun : std_logic;
  signal s_col, t_col, rgb : unsigned(11 downto 0);
  signal base_in : unsigned(11 downto 0) := (others => '0');
  signal t_code : unsigned(1 downto 0);
  signal seq_busy, busy_d, zstart, z_swap, ovr_z : std_logic := '0';
  signal n_run : cnt4_t;
  signal zr_ra, z_ra : unsigned(5 downto 0);
  signal zr_rd : std_logic_vector(RROW_W - 1 downto 0);
  signal z_rd : std_logic_vector(CELL_W - 1 downto 0);
  signal z_ink, z_blk : std_logic_vector(0 to 1);
  signal z_fill0, z_fill1 : unsigned(11 downto 0);
  signal zk_clocks : unsigned(10 downto 0);

  function base(x, y : integer) return unsigned is
    variable xv : unsigned(11 downto 0);
  begin
    xv := to_unsigned(x, 12) xor to_unsigned(y, 12);
    return to_unsigned((x * 37 + y * 1173 + to_integer(xv) * 256) mod 4096, 12);
  end function;
begin
  clk <= not clk after 12.5 ns when not stop;

  u_lines : entity work.gpu_hud_lines generic map (G_FLAT => true)
    port map (clk => clk, rst => rst, setup => setup, vw => vw, st => st, sight_en => sight_en,
              la_col => la_col, la_row => la_row, s_on => s_on, s_col => s_col, t_code => t_code,
              t_col => t_col, t_over => t_over, z_ra => z_ra, z_rd => z_rd, zr_ra => zr_ra,
              zr_rd => zr_rd, n_run => n_run, seq_busy => seq_busy,
              seq_clocks => open, sh_clocks => open, tx_clocks => open, overrun => overrun);
  -- as gpu_hud wires it
  busy_d <= seq_busy when rising_edge(clk);
  zstart <= busy_d and not seq_busy;
  u_stamp : entity work.gpu_hud_stamp generic map (G_FLAT => true)
    port map (clk => clk, rst => rst, start => zstart, n_z => n_run(3), zr_ra => zr_ra, zr_rd => zr_rd,
              z_ra => z_ra, z_rd => z_rd, la_col => la_col, la_row => la_row, z_ink => z_ink,
              z_blk => z_blk, z_fill0 => z_fill0, z_fill1 => z_fill1, z_swap => z_swap,
              zk_clocks => zk_clocks, overrun => ovr_z);
  u_face : entity work.gpu_hud_face generic map (G_FLAT => true)
    port map (clk => clk, rst => rst, setup => setup, vw => vw, st => st, la_col => la_col,
              la_row => la_row, s_on => s_on, s_col => s_col, t_code => t_code, t_col => t_col,
              t_over => t_over, base_in => base_in, z_ink => z_ink, z_blk => z_blk, z_fill0 => z_fill0,
              z_fill1 => z_fill1, z_swap => z_swap, rgb => rgb, busy => open);

  drive : process
    file o : text open write_mode is DUMP;
    file f : text;
    variable l, ol : line;
    variable sv : integer_vector(0 to 5);
    type iv_t is array (0 to 31) of integer;
    variable hc, hr : iv_t := (others => -1);
    variable r, c, i, oc, orow, bc, brow : integer;
  begin
    for k in 0 to NVIEWS - 1 loop
      vw <= read_view(VIEWS & integer'image(k));
      file_open(f, STATES & integer'image(k), read_mode);
      readline(f, l);
      for n in sv'range loop read(l, sv(n)); end loop;
      file_close(f);
      st <= (m => to_unsigned(sv(0), 16), nd => to_unsigned(sv(1), 16), ban => to_unsigned(sv(2), 4),
             bt => to_unsigned(sv(3), 8), rt => to_unsigned(sv(4), 8));
      if sv(5) = 1 then sight_en <= '1'; else sight_en <= '0'; end if;
      write(ol, "V " & integer'image(k));
      writeline(o, ol);
      r := V_ACTIVE + 1;
      c := 0;
      i := 0;
      loop
        la_col <= to_unsigned(c, 11);
        la_row <= to_unsigned(r, 10);
        if r = V_ACTIVE + 1 and c = 0 then setup <= '1'; else setup <= '0'; end if;
        hc(i mod 32) := c;
        hr(i mod 32) := r;
        -- the base of the column on la_col BASE_LAT cycles ago
        if i >= BASE_LAT then
          bc := hc((i - BASE_LAT) mod 32);
          brow := hr((i - BASE_LAT) mod 32);
          if brow < V_ACTIVE and bc < H_ACTIVE then base_in <= base(bc, brow); else base_in <= (others => '0'); end if;
        end if;
        wait until rising_edge(clk);
        if i >= FACE_LAT then
          oc := hc((i - FACE_LAT) mod 32);
          orow := hr((i - FACE_LAT) mod 32);
          if orow < V_ACTIVE and oc < H_ACTIVE then
            if oc = 0 then
              write(ol, integer'image(orow) & " " & integer'image(to_integer(zk_clocks)));
            end if;
            write(ol, " " & integer'image(to_integer(rgb)));
            if oc = H_ACTIVE - 1 then
              writeline(o, ol);
            end if;
          end if;
          exit when orow = V_ACTIVE - 1 and oc = H_ACTIVE - 1;
        end if;
        i := i + 1;
        if c = H_TOTAL - 1 then
          c := 0;
          if r = V_TOTAL - 1 then r := 0; else r := r + 1; end if;
        else
          c := c + 1;
        end if;
      end loop;
    end loop;
    write(ol, "TB_GPU_HUD_FACE PASS n=" & integer'image(NVIEWS) & " overrun="
              & std_logic'image(overrun or ovr_z)(2));
    writeline(output, ol);
    stop <= true;
    wait;
  end process;
end architecture;
