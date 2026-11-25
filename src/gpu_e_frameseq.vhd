-- gpu_frameseq: the frame sequencing of the engine's jobs and the buffer swap
-- (architecture §7b, ruling R54; ruling R59).
--
-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.
--
-- Equals engine.swap_sequence (and run_frames' swaps): at each frame tick the buffers
-- swap only if the engine has finished the back buffer, and the next job starts on
-- that tick; otherwise the front buffer is shown again and the engine carries on.
-- The first tick after reset starts the first job. Boundary: swap and job_start, both
-- high in the tick's cycle (a job's first cycle is its tick's, as the twin's job k
-- starts at tick k); a job whose last cycle is a tick's cycle is not finished at it.
-- No job starts while the engine is busy (ruling R71: a job is never started over a
-- running one, whatever the sequencer's own state).

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity gpu_frameseq is
  port (
    clk       : in  std_logic;
    rst       : in  std_logic;
    tick      : in  std_logic;           -- the frame's first cycle
    job_done  : in  std_logic;           -- the engine's job's last cycle
    busy      : in  std_logic;           -- the engine is not idle (no job starts then)
    job_start : out std_logic;
    swap      : out std_logic
  );
end entity;

architecture rtl of gpu_frameseq is
  signal started : std_logic := '0';     -- a job has been started since reset
  signal fin : std_logic := '0';         -- the job has finished (the engine is idle)
  signal go : std_logic;
begin
  go <= '1' when rst = '0' and tick = '1' and busy = '0' and (started = '0' or fin = '1') else '0';
  job_start <= go;
  swap <= go and started;

  process (clk)
  begin
    if rising_edge(clk) then
      if rst = '1' then
        started <= '0';
        fin <= '0';
      else
        if job_done = '1' then
          fin <= '1';
        end if;
        if go = '1' then
          started <= '1';
          fin <= '0';
        end if;
      end if;
    end if;
  end process;
end architecture;
