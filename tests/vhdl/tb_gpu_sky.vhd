-- tb_gpu_sky: gpu_sky against sky.row at (heading, screen row) cases (Stage 1b M5).
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Per case: a frame setup with the heading when it changes, then the look-ahead beam
-- from (row - 1, 798) through the blanking (the row's line setup and commit) to
-- (row, 799); the 800 pixels are dumped as "row v0 .. v799". Prints
-- "TB_GPU_SKY PASS n=<cases>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.densha_const_pkg.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity tb_gpu_sky is
  generic (VEC : string; DUMP : string);
end entity;

architecture sim of tb_gpu_sky is
  signal clk : std_logic := '0';
  signal stop : boolean := false;
  signal rst, fs_start : std_logic := '0';
  signal heading : yaw_t := (others => '0');
  signal la_col : unsigned(10 downto 0) := (others => '0');
  signal la_row : unsigned(9 downto 0) := (others => '0');
  signal sky : c12_t;
begin
  clk <= not clk after 12.5 ns when not stop;

  dut : entity work.gpu_sky
    port map (clk => clk, rst => rst, fs_start => fs_start, heading => heading,
              la_col => la_col, la_row => la_row, sky => sky);

  drive : process
    file f : text open read_mode is VEC;
    file o : text open write_mode is DUMP;
    variable l, ol : line;
    variable h, y, n : integer := 0;
    variable cur_h : integer := -1;
    type iv_t is array (0 to 2047) of integer;
    variable bx, by : iv_t;              -- the beam shown in cycle i (ring)
    type pix_t is array (0 to 799) of natural;
    variable pix : pix_t;
    variable i, r0, c0, r, c : integer;
  begin
    rst <= '1';
    wait until rising_edge(clk);
    rst <= '0';
    while not endfile(f) loop
      readline(f, l); read(l, h); read(l, y);
      if h /= cur_h then
        for k in 1 to 40 loop wait until rising_edge(clk); end loop;   -- the line setup ends
        heading <= to_unsigned(h, heading'length);
        fs_start <= '1';
        wait until rising_edge(clk);
        fs_start <= '0';
        for k in 1 to 200 loop wait until rising_edge(clk); end loop;
        cur_h := h;
      end if;
      if y = 0 then r0 := V_TOTAL - 1; else r0 := y - 1; end if;
      r := r0; c := H_ACTIVE - 2;
      i := 0;
      loop
        la_col <= to_unsigned(c, 11); la_row <= to_unsigned(r, 10);
        bx(i mod 2048) := c; by(i mod 2048) := r;
        wait until rising_edge(clk);
        -- the values of cycle i are seen now
        if i >= SKY_LAT then
          c0 := bx((i - SKY_LAT) mod 2048);
          if by((i - SKY_LAT) mod 2048) = y and c0 < H_ACTIVE then
            pix(c0) := to_integer(sky);
          end if;
          exit when by((i - SKY_LAT) mod 2048) = y and c0 = H_ACTIVE - 1;
        end if;
        i := i + 1;
        if c = H_TOTAL - 1 then
          c := 0;
          if r = V_TOTAL - 1 then r := 0; else r := r + 1; end if;
        else
          c := c + 1;
        end if;
      end loop;
      write(ol, integer'image(y));
      for k in 0 to 799 loop write(ol, " " & integer'image(pix(k))); end loop;
      writeline(o, ol);
      n := n + 1;
    end loop;
    write(ol, "TB_GPU_SKY PASS n=" & integer'image(n));
    writeline(output, ol);
    stop <= true;
    wait;
  end process;
end architecture;
