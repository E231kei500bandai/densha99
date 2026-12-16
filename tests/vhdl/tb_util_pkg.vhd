-- tb_util_pkg: testbench helpers for Densha 99 (simulation only).
-- Drafted with generative AI (Claude Opus, Stage 1 coder session).
--
-- read_view: a view file holds the 28 view_t fields in record order, one per
-- line, as a decimal integer optionally followed by the field name. A value
-- that does not fit its field stops the simulation.

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.densha_pkg.all;

package tb_util_pkg is
  impure function read_view(path : string) return view_t;
  function hex3(c : unsigned(11 downto 0)) return string;
end package;

package body tb_util_pkg is

  constant HEX : string(1 to 16) := "0123456789ABCDEF";

  function hex3(c : unsigned(11 downto 0)) return string is
  begin
    return HEX(to_integer(c(11 downto 8)) + 1) & HEX(to_integer(c(7 downto 4)) + 1)
           & HEX(to_integer(c(3 downto 0)) + 1);
  end function;

  impure function read_view(path : string) return view_t is
    file f : text open read_mode is path;
    variable l : line;
    variable vals : integer_vector(0 to VIEW_FIELDS - 1);
    variable v : view_t;
    -- field widths in record order; 0 marks an enum (checked by its 'val)
    constant WIDTH : integer_vector(0 to VIEW_FIELDS - 1) :=
      (0, 8, 24, 1, 12, 16, 12, 1, 1, 16, 16, 3, 4, 1, 1, 1, 1, 1, 0, 12, 16, 1, 24, 0, 10, 3, 1, 1);

    function u(x, w : integer) return unsigned is
    begin
      return to_unsigned(x, w);
    end function;

    function b(x : integer) return std_logic is
    begin
      if x = 1 then return '1'; end if;
      return '0';
    end function;
  begin
    for i in vals'range loop
      assert not endfile(f) report "view file " & path & ": too few lines" severity failure;
      readline(f, l);
      read(l, vals(i));
      if WIDTH(i) > 0 then
        assert vals(i) >= 0 and vals(i) < 2 ** WIDTH(i)
          report "view field " & integer'image(i) & " = " & integer'image(vals(i))
                 & " does not fit " & integer'image(WIDTH(i)) & " bits" severity failure;
      end if;
    end loop;
    assert vals(0) >= 0 and vals(0) <= mode_t'pos(mode_t'high) report "mode out of range" severity failure;
    assert vals(18) >= 0 and vals(18) <= aspect_t'pos(aspect_t'high) report "aspect out of range" severity failure;
    assert vals(23) >= 0 and vals(23) <= banner_t'pos(banner_t'high) report "banner out of range" severity failure;
    v.mode      := mode_t'val(vals(0));
    v.frame_ctr := u(vals(1), 8);
    v.pos_mm    := u(vals(2), 24);
    v.leg       := b(vals(3));
    v.speed_bcd := u(vals(4), 12);
    v.dist_bcd  := u(vals(5), 16);
    v.err_bcd   := u(vals(6), 12);
    v.err_over  := b(vals(7));
    v.dock      := b(vals(8));
    v.sw        := std_logic_vector(u(vals(9), 16));
    v.gap_mask  := std_logic_vector(u(vals(10), 16));
    v.p_notch   := u(vals(11), 3);
    v.b_notch   := u(vals(12), 4);
    v.eb_armed  := b(vals(13));
    v.eb_dump   := b(vals(14));
    v.power_cut := b(vals(15));
    v.overspeed := b(vals(16));
    v.ats       := b(vals(17));
    v.aspect    := aspect_t'val(vals(18));
    v.limit_bcd := u(vals(19), 12);
    v.time_bcd  := u(vals(20), 16);
    v.time_late := b(vals(21));
    v.score_bcd := u(vals(22), 24);
    v.banner    := banner_t'val(vals(23));
    v.wipe      := u(vals(24), 10);
    v.rank      := u(vals(25), 3);
    v.fx_flash  := b(vals(26));
    v.fx_shake  := b(vals(27));
    return v;
  end function;

end package body;
