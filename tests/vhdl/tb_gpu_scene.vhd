-- tb_gpu_scene: the scene build and drop rule for a list of positions (Stage 1b M4).
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point:
-- tests/vhdl/tb_gpu_draw.vhd.
--
-- Per position: prep, the scene phase SCENE_PREP + 4 cycles later, then every entry
-- through head / adv (one per 60 cycles, as instances are drawn). Writes DUMP: a line
-- "P <heading> <scene cycles> <drop cycles>" and one line per entry (model tx ty tz
-- rel mirror tone prot bound). Prints "TB_GPU_SCENE PASS n=<positions>" (FAIL if done
-- never came or came in a cycle that was not the phases' last, or if at a done in the
-- scene phase `empty` differs from `fin` one cycle later: the list is empty exactly
-- when the scene says so). EMPTY: the test-only generic, every candidate invisible.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.gpu_const_pkg.all;
use work.gpu_pkg.all;

entity tb_gpu_scene is
  generic (
    VEC   : string;
    DUMP  : string;
    LIMIT : natural := 1536;
    FLAT  : boolean := true;
    EMPTY : boolean := false
  );
end entity;

architecture sim of tb_gpu_scene is
  signal clk  : std_logic := '0';
  signal stop : boolean := false;
  signal prep, start, adv : std_logic := '0';
  signal pos : unsigned(23 downto 0) := (others => '0');
  signal ph_scene, ph_drop, done, head_v, fin, sc_empty : std_logic;
  signal heading : yaw_t;
  signal head : lent_t;
begin
  clk <= not clk after 12.5 ns when not stop;

  u_s : entity work.gpu_scene generic map (G_FLAT => FLAT, G_LIMIT => LIMIT, G_EMPTY => EMPTY)
    port map (clk => clk, prep => prep, pos => pos, start => start, ph_scene => ph_scene,
              ph_drop => ph_drop, done => done, heading => heading, head => head,
              head_v => head_v, fin => fin, empty => sc_empty, adv => adv);

  drive : process
    file f : text open read_mode is VEC;
    file o : text open write_mode is DUMP;
    variable l, ol : line;
    variable p : integer;
    variable n, ns, nd, w : natural := 0;
    variable bad : boolean := false;
    variable b : integer;
    variable emp, at_scene : std_logic := '0';
  begin
    wait until rising_edge(clk);
    while not endfile(f) loop
      readline(f, l);
      read(l, p);
      pos <= to_unsigned(p, 24);
      prep <= '1';
      wait until rising_edge(clk);
      prep <= '0';
      for i in 1 to SCENE_PREP + 3 loop wait until rising_edge(clk); end loop;
      start <= '1';
      ns := 0; nd := 0;
      loop
        wait until rising_edge(clk);
        start <= '0';
        if ph_scene = '1' then ns := ns + 1; end if;
        if ph_drop = '1' then nd := nd + 1; end if;
        if done = '1' then
          -- done must be in a phase cycle, and the next cycle in none
          if ph_scene = '0' and ph_drop = '0' then bad := true; end if;
          emp := sc_empty; at_scene := ph_scene;
          exit;
        end if;
        if ns + nd > 200000 then bad := true; exit; end if;
      end loop;
      wait until rising_edge(clk);
      if ph_scene = '1' or ph_drop = '1' then bad := true; end if;
      if at_scene = '1' and emp /= fin then
        report "tb_gpu_scene: empty at the scene's done is not fin a cycle later" severity error;
        bad := true;
      end if;
      write(ol, string'("P ") & integer'image(to_integer(heading)) & " " & integer'image(ns) &
            " " & integer'image(nd));
      writeline(o, ol);
      loop
        exit when fin = '1' and head_v = '0';
        if head_v = '1' then
          if head.inst.mirror = '1' then b := 1; else b := 0; end if;
          write(ol, integer'image(to_integer(head.inst.model)) & " " &
                integer'image(to_integer(head.inst.tx)) & " " & integer'image(to_integer(head.inst.ty)) &
                " " & integer'image(to_integer(head.inst.tz)) & " " &
                integer'image(to_integer(head.inst.rel)) & " " & integer'image(b) & " " &
                integer'image(to_integer(head.inst.tone)) & " ");
          if head.prot = '1' then write(ol, string'("1 ")); else write(ol, string'("0 ")); end if;
          write(ol, integer'image(head.bound));
          writeline(o, ol);
          adv <= '1';
          wait until rising_edge(clk);
          adv <= '0';
          for i in 1 to 59 loop wait until rising_edge(clk); end loop;
        else
          w := w + 1;
          wait until rising_edge(clk);
          if w > 1000000 then bad := true; exit; end if;
        end if;
      end loop;
      n := n + 1;
    end loop;
    write(ol, string'("TB_GPU_SCENE "));
    if bad then write(ol, string'("FAIL")); else write(ol, string'("PASS")); end if;
    write(ol, string'(" n=") & integer'image(n));
    writeline(output, ol);
    stop <= true;
    wait;
  end process;
end architecture;
