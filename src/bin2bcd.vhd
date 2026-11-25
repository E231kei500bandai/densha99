-- bin2bcd: sequential binary to BCD conversion (double-dabble), architecture §4.
--
-- Drafted with generative AI (Claude Opus, Stage 2 coder session) for the
-- CPE 487 final project. Starting point: none (no course lab converts binary
-- to BCD; the Lab 1/4 seven-segment decoders take hex nibbles).
--
-- A `start` pulse latches `bin`. Each following cycle adds 3 to every BCD digit
-- that is 5 or more, then shifts the next input bit (MSB first) into the digits.
-- After BIN_BITS iterations `bcd` is loaded and `done` pulses: BIN_BITS + 1
-- cycles from the start pulse. `bcd` holds until the next done. A start while
-- busy restarts with the new value. DIGITS must cover 2^BIN_BITS - 1 for every
-- value the caller feeds it (8 bits / 3 digits for km/h, 14 / 4 for metres).
-- Twin: tools/densha/physics.py bcd().

library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity bin2bcd is
  generic (
    BIN_BITS : positive := 8;
    DIGITS   : positive := 3
  );
  port (
    clk   : in  std_logic;
    rst   : in  std_logic;
    start : in  std_logic;
    bin   : in  unsigned(BIN_BITS - 1 downto 0);
    bcd   : out unsigned(4 * DIGITS - 1 downto 0);
    done  : out std_logic
  );
end entity;

architecture rtl of bin2bcd is
  subtype iter_t is integer range 0 to BIN_BITS;      -- iterations left; 0 = idle
  signal left   : iter_t := 0;
  signal src    : unsigned(BIN_BITS - 1 downto 0) := (others => '0');
  signal sh     : unsigned(4 * DIGITS - 1 downto 0) := (others => '0');
  signal res    : unsigned(4 * DIGITS - 1 downto 0) := (others => '0');
  signal done_r : std_logic := '0';
begin
  assert BIN_BITS >= 2 report "bin2bcd: BIN_BITS must be at least 2" severity failure;

  process (clk)
    variable a : unsigned(4 * DIGITS - 1 downto 0);
  begin
    if rising_edge(clk) then
      done_r <= '0';
      if rst = '1' then
        left <= 0;
        src  <= (others => '0');
        sh   <= (others => '0');
        res  <= (others => '0');
      elsif start = '1' then
        src  <= bin;
        sh   <= (others => '0');
        left <= BIN_BITS;
      elsif left > 0 then
        a := sh;
        for d in 0 to DIGITS - 1 loop
          if a(4 * d + 3 downto 4 * d) >= 5 then
            a(4 * d + 3 downto 4 * d) := a(4 * d + 3 downto 4 * d) + 3;
          end if;
        end loop;
        a := a(4 * DIGITS - 2 downto 0) & src(BIN_BITS - 1);
        sh   <= a;
        src  <= src(BIN_BITS - 2 downto 0) & '0';
        left <= left - 1;
        if left = 1 then
          res    <= a;
          done_r <= '1';
        end if;
      end if;
    end if;
  end process;

  bcd  <= res;
  done <= done_r;
end architecture;
