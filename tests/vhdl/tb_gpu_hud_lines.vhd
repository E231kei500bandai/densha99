-- tb_gpu_hud_lines: gpu_hud_lines (the HUD's frame side, Stage 5c M2) over whole
-- frames. Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session);
-- starting point: tests/vhdl/tb_gpu_face.vhd.
--
-- Per view k (VIEWS & k: the tb_util_pkg view format; STATES & k: "m nd ban bt rt
-- sight"): the look-ahead beam from row V_ACTIVE + 1 (setup pulsed at its column 0)
-- through vertical blanking and rows 0 .. V_ACTIVE - 1, every column, as the
-- scan-out runs it. Dumps, per view, "V k seq_clocks", then per row "R y sh tx"
-- (the clocks the rasterisers took to draw it) and "P x s_on s_col t_code t_col
-- t_over" for every pixel either buffer draws.
-- Prints "TB_GPU_HUD_LINES PASS n=<views> overrun=<0|1>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.gpu_hud_pkg.all;
use work.gpu_hud_const_pkg.all;
use work.tb_util_pkg.all;

entity tb_gpu_hud_lines is
  generic (VIEWS : string; STATES : string; NVIEWS : positive; DUMP : string);
end entity;

architecture sim of tb_gpu_hud_lines is
  constant LAT : natural := 3;
  signal clk : std_logic := '0';
  signal stop : boolean := false;
  signal rst : std_logic := '0';
  signal setup : std_logic := '0';
  signal vw : view_t := VIEW_ZERO;
  signal st : hud_state_t := HUD_RESET;
  signal sight_en : std_logic := '0';
  signal la_col : unsigned(10 downto 0) := (others => '0');
  signal la_row : unsigned(9 downto 0) := (others => '0');
  signal s_on, t_over, seq_busy, overrun : std_logic;
  signal s_col, t_col : unsigned(11 downto 0);
  signal t_code : unsigned(1 downto 0);
  signal seq_clocks : unsigned(15 downto 0);
  signal sh_clocks, tx_clocks : unsigned(10 downto 0);
begin
  clk <= not clk after 12.5 ns when not stop;

  dut : entity work.gpu_hud_lines generic map (G_FLAT => true)
    port map (clk => clk, rst => rst, setup => setup, vw => vw, st => st, sight_en => sight_en,
              la_col => la_col, la_row => la_row, s_on => s_on, s_col => s_col, t_code => t_code,
              t_col => t_col, t_over => t_over, n_run => open, seq_busy => seq_busy,
              seq_clocks => seq_clocks, sh_clocks => sh_clocks, tx_clocks => tx_clocks, overrun => overrun);

  drive : process
    file o : text open write_mode is DUMP;
    file f : text;
    variable l, ol : line;
    variable sv : integer_vector(0 to 5);
    type iv_t is array (0 to 7) of integer;
    variable hc, hr : iv_t := (others => -1);
    variable r, c, i, oc, orow : integer;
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
      r := V_ACTIVE + 1;
      c := 0;
      i := 0;
      loop
        la_col <= to_unsigned(c, 11);
        la_row <= to_unsigned(r, 10);
        if r = V_ACTIVE + 1 and c = 0 then setup <= '1'; else setup <= '0'; end if;
        hc(i mod 8) := c;
        hr(i mod 8) := r;
        wait until rising_edge(clk);
        -- the beam LAT cycles ago: its pixel is on the outputs now
        if i >= LAT then
          oc := hc((i - LAT) mod 8);
          orow := hr((i - LAT) mod 8);
          if orow < V_ACTIVE and oc < H_ACTIVE then
            if oc = 0 then
              write(ol, "R " & integer'image(orow) & " " & integer'image(to_integer(sh_clocks)) & " "
                        & integer'image(to_integer(tx_clocks)));
              writeline(o, ol);
            end if;
            if s_on = '1' or t_code /= "00" then
              write(ol, "P " & integer'image(oc) & " " & std_logic'image(s_on)(2) & " "
                        & integer'image(to_integer(s_col)) & " " & integer'image(to_integer(t_code)) & " "
                        & integer'image(to_integer(t_col)) & " " & std_logic'image(t_over)(2));
              writeline(o, ol);
            end if;
          end if;
          exit when orow = V_ACTIVE - 1 and oc = H_ACTIVE - 1;
        end if;
        if r = V_TOTAL - 1 and c = 0 then
          write(ol, "V " & integer'image(k) & " " & integer'image(to_integer(seq_clocks)));
          writeline(o, ol);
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
    write(ol, "TB_GPU_HUD_LINES PASS n=" & integer'image(NVIEWS) & " overrun=" & std_logic'image(overrun)(2));
    writeline(output, ol);
    stop <= true;
    wait;
  end process;
end architecture;
