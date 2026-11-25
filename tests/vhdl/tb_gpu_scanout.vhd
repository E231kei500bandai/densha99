-- tb_gpu_scanout: gpu_scanout (with its sky) over a front buffer, against
-- scanout.scene_rows and the sight marks (Stage 1b M5). Drafted with generative AI
-- (Claude Opus, Stage 1b coder session); starting point: tests/vhdl/tb_gpu_sky.vhd.
--
-- The front buffer is a model of gpu_fb's scan-out port: sr_data 3 cycles after
-- sr_addr; an address past the buffer with sr_en high fails. A frame setup with
-- HEADING, then the look-ahead beam runs continuously from (FIRST - 1, 790) to
-- (LAST, 799); rows FIRST .. LAST are dumped as "row v0 .. v799". Prints
-- "TB_GPU_SCANOUT PASS n=<rows>".

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.densha_const_pkg.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity tb_gpu_scanout is
  generic (BUF : string; DUMP : string; HEADING : natural; SIGHT : natural; VALID : natural;
           FIRST : natural; LAST : natural);
end entity;

architecture sim of tb_gpu_scanout is
  signal clk : std_logic := '0';
  signal stop : boolean := false;
  signal rst, fs_start, sight_on, front_valid : std_logic := '0';
  signal la_col : unsigned(10 downto 0) := (others => '0');
  signal la_row : unsigned(9 downto 0) := (others => '0');
  signal sr_en : std_logic;
  signal sr_addr : faddr_t;
  signal sr_data : c12_t := (others => '0');
  signal ext_scene : c12_t;
begin
  clk <= not clk after 12.5 ns when not stop;

  dut : entity work.gpu_scanout
    port map (clk => clk, rst => rst, fs_start => fs_start,
              heading => to_unsigned(HEADING, G_YAW_LOG2), sight_on => sight_on,
              front_valid => front_valid, la_col => la_col, la_row => la_row,
              sr_en => sr_en, sr_addr => sr_addr, sr_data => sr_data, ext_scene => ext_scene);

  mem : process
    file f : text open read_mode is BUF;
    type m_t is array (0 to G_BUF_PIXELS - 1) of natural range 0 to 4095;
    variable m : m_t;
    variable l : line;
    variable v : integer;
    variable d1, d2 : natural := 0;
  begin
    for a in 0 to G_BUF_PIXELS - 1 loop
      readline(f, l); read(l, v); m(a) := v;
    end loop;
    loop
      wait until rising_edge(clk);
      sr_data <= to_unsigned(d2, 12);
      d2 := d1;
      if sr_en = '1' then
        assert to_integer(sr_addr) < G_BUF_PIXELS report "scan-out read past the buffer" severity failure;
        d1 := m(to_integer(sr_addr));
      end if;
    end loop;
  end process;

  drive : process
    file o : text open write_mode is DUMP;
    variable ol : line;
    variable n : integer := 0;
    type iv_t is array (0 to 2047) of integer;
    variable bx, by : iv_t;
    type pix_t is array (0 to 799) of natural;
    variable pix : pix_t;
    variable i, x, y, r, c : integer;
  begin
    rst <= '1';
    if SIGHT = 1 then sight_on <= '1'; end if;
    if VALID = 1 then front_valid <= '1'; end if;
    wait until rising_edge(clk);
    rst <= '0';
    wait for 1 ns;                      -- the buffer model has loaded at time 0
    wait until rising_edge(clk);
    fs_start <= '1';
    wait until rising_edge(clk);
    fs_start <= '0';
    for k in 1 to 200 loop wait until rising_edge(clk); end loop;
    r := FIRST - 1; c := 790; i := 0;
    loop
      la_col <= to_unsigned(c, 11); la_row <= to_unsigned(r, 10);
      bx(i mod 2048) := c; by(i mod 2048) := r;
      wait until rising_edge(clk);
      if i >= SCAN_LAT then
        x := bx((i - SCAN_LAT) mod 2048);
        y := by((i - SCAN_LAT) mod 2048);
        if y >= FIRST and y <= LAST and x < H_ACTIVE then
          pix(x) := to_integer(ext_scene);
          if x = H_ACTIVE - 1 then
            write(ol, integer'image(y));
            for k in 0 to 799 loop write(ol, " " & integer'image(pix(k))); end loop;
            writeline(o, ol);
            n := n + 1;
            exit when y = LAST;
          end if;
        end if;
      end if;
      i := i + 1;
      if c = H_TOTAL - 1 then c := 0; r := r + 1; else c := c + 1; end if;
    end loop;
    write(ol, "TB_GPU_SCANOUT PASS n=" & integer'image(n));
    writeline(output, ol);
    stop <= true;
    wait;
  end process;
end architecture;
