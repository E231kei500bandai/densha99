-- probe_bool: does this Vivado apply a boolean generic given as synth_design
-- -generic G_B=false? (Stage 5b, ruling R73: the flat build is -generic G_3D=false;
-- run by scripts/build_probe.tcl.)
-- Drafted with generative AI (Claude Opus, Coder99 session). Starting point: none.
-- Not part of the game. The register that survives names the value elaboration saw:
-- probe_true_q when G_B is true, probe_false_q when it is false; DONT_TOUCH keeps it.

library ieee;
use ieee.std_logic_1164.all;

entity probe_bool is
  generic (G_B : boolean := true);
  port (clk, a : in std_logic; y : out std_logic);
end entity;

architecture rtl of probe_bool is
begin
  g_t : if G_B generate
    signal probe_true_q : std_logic := '0';
    attribute DONT_TOUCH : string;
    attribute DONT_TOUCH of probe_true_q : signal is "TRUE";
  begin
    probe_true_q <= a when rising_edge(clk);
    y <= probe_true_q;
  end generate;
  g_f : if not G_B generate
    signal probe_false_q : std_logic := '0';
    attribute DONT_TOUCH : string;
    attribute DONT_TOUCH of probe_false_q : signal is "TRUE";
  begin
    probe_false_q <= a when rising_edge(clk);
    y <= probe_false_q;
  end generate;
end architecture;
