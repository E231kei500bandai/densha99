-- tb_gpu_frameseq: gpu_frameseq with a stand-in engine whose job k takes the k-th
-- cycle count of VEC, ticks every FRAME cycles (Stage 1b M4). Drafted with generative
-- AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Prints "TB_GPU_FRAMESEQ PASS shown=<v1>,<v2>,..": per tick 1 .. n, the job (view)
-- whose picture is in front during the frame that tick starts (-1 before the first).
-- RST_AT >= 0: a one-cycle reset of the sequencer alone in that cycle, the stand-in
-- engine running on (ruling R71: no job starts while the engine is busy; FAIL if one
-- does). The stand-in's busy is high from the cycle after its start to its last.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;

entity tb_gpu_frameseq is
  generic (
    VEC   : string;
    FRAME : positive := 100;
    RST_AT : integer := -1
  );
end entity;

architecture sim of tb_gpu_frameseq is
  signal clk : std_logic := '0';
  signal stop : boolean := false;
  signal rst, tick, job_done, job_start, swap, busy : std_logic := '0';
begin
  clk <= not clk after 12.5 ns when not stop;

  u : entity work.gpu_frameseq
    port map (clk => clk, rst => rst, tick => tick, job_done => job_done, busy => busy,
              job_start => job_start, swap => swap);

  drive : process
    file f : text open read_mode is VEC;
    type iv_t is array (0 to 999) of natural;
    variable cyc : iv_t;
    variable l, ol : line;
    variable n, v : natural := 0;
    variable t, last_c : natural := 0;
    variable running, bad : boolean := false;
    variable front, cur : integer := -1;
  begin
    while not endfile(f) loop
      readline(f, l); read(l, v); cyc(n) := v; n := n + 1;
    end loop;
    rst <= '1';
    wait until rising_edge(clk);
    rst <= '0';
    write(ol, string'("TB_GPU_FRAMESEQ "));
    for k in 0 to n loop
      for c in 0 to FRAME - 1 loop
        if c = 0 then tick <= '1'; else tick <= '0'; end if;
        -- the stand-in engine: a job started in cycle s with C cycles ends in s + C - 1
        if running and t = last_c then job_done <= '1'; else job_done <= '0'; end if;
        if running then busy <= '1'; else busy <= '0'; end if;
        if t = RST_AT then rst <= '1'; else rst <= '0'; end if;
        wait for 1 ns;
        if job_start = '1' then
          if running then bad := true; end if;       -- started while the engine is busy
          if swap = '1' then front := cur; end if;
          if k < n then
            cur := k; last_c := t + cyc(k) - 1; running := true;
          end if;
        end if;
        wait until rising_edge(clk);
        if running and t = last_c then running := false; end if;
        t := t + 1;
      end loop;
      if k >= 1 then
        if k > 1 then write(ol, string'(",")); else write(ol, string'("shown=")); end if;
        write(ol, integer'image(front));
      end if;
    end loop;
    if bad then write(ol, string'(" FAIL")); else write(ol, string'(" PASS")); end if;
    writeline(output, ol);
    stop <= true;
    wait;
  end process;
end architecture;
