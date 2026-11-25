-- probe_asserts: does Vivado synthesis stop on a failing elaboration-time assert?
-- (docs/followups.md §4 "CHK" and §5 "game_fsm"; run by scripts/build_probe.tcl.)
-- Drafted with generative AI (Claude Opus, Stage 5 coder session). Starting point: none.
-- Not part of the game. MODE selects the case:
--   0  every check passes (control: must synthesise)
--   1  a failing concurrent assert in the architecture, on constants (game_fsm's form)
--   2  a failing assert inside a constant function called for a constant (densha_render's CHK)
--   3  as 1, the condition computed by a function with a while loop (game_fsm's stop_count)

library ieee;
use ieee.std_logic_1164.all;

entity probe_asserts is
  generic (MODE : natural := 0);
  port (a : in std_logic; y : out std_logic);
end entity;

architecture rtl of probe_asserts is
  function check(c : boolean; msg : string) return boolean is
  begin
    assert c report "PROBE_FUNCTION_ASSERT: " & msg severity failure;
    return c;
  end function;

  function count_to(n : natural) return natural is
    variable i : natural := 0;
  begin
    while i < n loop
      i := i + 1;
    end loop;
    return i;
  end function;

  constant CHK : boolean := check(MODE /= 2, "mode 2 fails here");
begin
  assert MODE /= 1 report "PROBE_CONCURRENT_ASSERT: mode 1 fails here" severity failure;
  assert MODE /= 3 or count_to(5) = 6
    report "PROBE_WHILE_ASSERT: mode 3 fails here" severity failure;
  y <= not a;
end architecture;
