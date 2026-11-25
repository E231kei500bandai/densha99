-- tb_gpu_face: gpu_face against hud.overlay's layers for views x rows (Stage 1b M5).
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point:
-- tests/vhdl/tb_gpu_sky.vhd.
--
-- Per view (VIEWS & k, the tb_util_pkg view format) and per row of ROWS: the look-ahead
-- beam from (row - 1, 798) to (row, 799); dumps "row on0 c0 on1 c1 .. on799 c799".
-- Prints "TB_GPU_FACE PASS n=<view rows>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.densha_pkg.all;
use work.densha_const_pkg.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;
use work.tb_util_pkg.all;

entity tb_gpu_face is
  generic (VIEWS : string; NVIEWS : positive; ROWS : string; DUMP : string);
end entity;

architecture sim of tb_gpu_face is
  signal clk : std_logic := '0';
  signal stop : boolean := false;
  signal vw : view_t := VIEW_ZERO;
  signal la_col : unsigned(10 downto 0) := (others => '0');
  signal la_row : unsigned(9 downto 0) := (others => '0');
  signal face : c12_t;
  signal face_on : std_logic;
begin
  clk <= not clk after 12.5 ns when not stop;

  dut : entity work.gpu_face
    port map (clk => clk, vw => vw, la_col => la_col, la_row => la_row, face => face,
              face_on => face_on);

  drive : process
    file o : text open write_mode is DUMP;
    file f : text;
    variable l, ol : line;
    variable y, n : integer := 0;
    type iv_t is array (0 to 2047) of integer;
    variable bx, by : iv_t;
    type pix_t is array (0 to 799) of natural;
    variable pc, pon : pix_t;
    variable i, c0, r, c : integer;
  begin
    for k in 0 to NVIEWS - 1 loop
      vw <= read_view(VIEWS & integer'image(k));
      file_open(f, ROWS, read_mode);
      while not endfile(f) loop
        readline(f, l); read(l, y);
        r := y - 1; c := H_ACTIVE - 2; i := 0;
        loop
          la_col <= to_unsigned(c, 11); la_row <= to_unsigned(r, 10);
          bx(i mod 2048) := c; by(i mod 2048) := r;
          wait until rising_edge(clk);
          if i >= FACE_LAT then
            c0 := bx((i - FACE_LAT) mod 2048);
            if by((i - FACE_LAT) mod 2048) = y and c0 < H_ACTIVE then
              pc(c0) := to_integer(face);
              if face_on = '1' then pon(c0) := 1; else pon(c0) := 0; end if;
            end if;
            exit when by((i - FACE_LAT) mod 2048) = y and c0 = H_ACTIVE - 1;
          end if;
          i := i + 1;
          if c = H_TOTAL - 1 then c := 0; r := r + 1; else c := c + 1; end if;
        end loop;
        write(ol, integer'image(y));
        for x in 0 to 799 loop
          write(ol, " " & integer'image(pon(x)) & " ");
          if pon(x) = 1 then write(ol, integer'image(pc(x))); else write(ol, string'("0")); end if;
        end loop;
        writeline(o, ol);
        n := n + 1;
      end loop;
      file_close(f);
    end loop;
    write(ol, "TB_GPU_FACE PASS n=" & integer'image(n));
    writeline(output, ol);
    stop <= true;
    wait;
  end process;
end architecture;
